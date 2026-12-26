# -*- coding: utf-8 -*-
"""
listener.py - слух и голос программы "Арсенал".

Исправления этой версии:
  1. Озвучка больше не "срывается" на чужой офлайн-голос: edge-tts синтез
     получил нормальные ретраи, тайм-аут и восстановление аудиоустройства.
  2. Убран вечный зависон (программа переставала слышать через ~час):
     - сторожевой таймер на флаг SPEAKING;
     - офлайн-синтез (pyttsx3/SAPI) вынесен в отдельный поток с CoInitialize
       и жёстким тайм-аутом, чтобы он не мог заблокировать поток озвучки;
     - микрофон переоткрывается по возрасту/ошибкам/"мёртвому" сигналу;
     - шумовой порог (_ambient) ограничен сверху и не уползает вверх.
  3. Тихий лог: "Слушаю..." печатается один раз, а не в каждом цикле.
"""

import io
import os
import re
import time
import queue
import asyncio
import threading
import tempfile
import config
from collections import deque

try:
    import numpy as np
except Exception:
    np = None

try:
    import sounddevice as sd
except Exception:
    sd = None

wav = None          # подключается при первом распознавании, см. _wavfile()


def _wavfile():
    """
    scipy.io.wavfile тянет за собой весь scipy (~150 мс запуска), а нужен
    только в момент записи WAV для распознавания. Поэтому - лениво.
    """
    global wav
    if wav is None:
        try:
            import scipy.io.wavfile as _модуль
            wav = _модуль
        except Exception:
            wav = False
    return wav or None

try:
    import speech_recognition as sr
except Exception:
    sr = None

try:
    import edge_tts
except Exception:
    edge_tts = None

try:
    import miniaudio
except Exception:
    miniaudio = None

try:
    import pygame
except Exception:
    pygame = None

try:
    import silero_voice
except Exception:
    silero_voice = None

# ============================ НАСТРОЙКИ ============================

VOICE = os.environ.get("ARSENAL_VOICE", "ru-RU-DmitryNeural")
VOICE_RATE = os.environ.get("ARSENAL_VOICE_RATE", "+20%")
RECOGNIZE_LANG = "ru-RU"
# Прокси для edge-tts. Нужен, если провайдер режет speech.platform.bing.com.
# Пример: set ARSENAL_TTS_PROXY=http://127.0.0.1:2080
TTS_PROXY = os.environ.get("ARSENAL_TTS_PROXY") or None

# Что использовать основным голосом:
#   "offline" (по умолчанию) - Silero, работает без интернета и обходов блокировок;
#   "edge" - сначала пробовать облачный ru-RU-DmitryNeural, Silero как резерв.
TTS_MODE = os.environ.get("ARSENAL_TTS_MODE", "offline").strip().lower()

# Каким голосом говорить, если сеть недоступна (подстрока имени SAPI-голоса).
# По умолчанию ищем мужской; в чистой Windows русский мужской обычно отсутствует.
OFFLINE_VOICE_HINT = os.environ.get("ARSENAL_OFFLINE_VOICE", "").strip().lower()

SAMPLE_RATE = 16000
TTS_SAMPLE_RATE = 24000
CHUNK_SEC = 0.03
CHUNK = int(SAMPLE_RATE * CHUNK_SEC)

# Не обрываем фразу, если пользователь ненадолго задумался, например
# сразу после «в каком году...». Небольшая задержка важнее потери вопроса.
SILENCE_LIMIT = 1.05
PRE_BUFFER_SEC = 0.75
MIN_SPEECH_SEC = 0.20
MAX_DURATION = 30.0

FIRST_CHUNK_CHARS = 70
MAX_CHUNK_CHARS = 220
MIN_CHUNK_CHARS = 12
SENT_SLACK = 15
PREFETCH = 1

# Синтез: даём больше попыток и жёсткий тайм-аут на каждую
SYNTH_TIMEOUT = 12.0          # ожидание готового куска в конвейере
SYNTH_ATTEMPT_TIMEOUT = 8.0   # тайм-аут одной попытки edge-tts
SYNTH_ATTEMPTS = 3
SYNTH_BACKOFF = (0.05, 0.4, 1.2)

# Защита от вечного зависания
MAX_SPEAK_SEC = 180.0         # дольше этого одна реплика не говорится
SPEAK_WAIT_LIMIT = 30.0       # сколько listen_command ждёт конца озвучки
OFFLINE_TTS_TIMEOUT = 25.0    # тайм-аут офлайн-синтеза (SAPI умеет виснуть)
PCM_IDLE_CLOSE_SEC = 25.0     # закрывать выходное устройство после простоя

# Здоровье микрофона
#
# ВАЖНО: "переоткрыть" здесь всегда значит "открыть ЗАНОВО ТО ЖЕ САМОЕ
# устройство, которое выбрал пользователь". Другой микрофон Арсенал не
# берёт никогда. Переоткрытие нужно потому, что аудиопоток PortAudio на
# Windows со временем умирает молча: устройство числится рабочим, а данные
# перестают приходить. Тогда Арсенал "глохнет" до перезапуска программы.
MIC_MAX_AGE_SEC = 900.0       # раз в 15 минут обновляем поток ТОГО ЖЕ входа
MIC_DEAD_SEC = 60.0           # столько цифровой тишины -> поток оживляем
# 20 секунд было слишком мало: человек мог просто молчать, а Арсенал в это
# время закрывал и открывал поток. Минута - разумный порог, за неё точно
# бывает хоть какой-то звук в комнате.
MIC_READ_TIMEOUT_SEC = 6.0    # столько нет данных при чтении -> поток мёртв
MIC_WATCHDOG_SEC = 2.0        # как часто сторож проверяет поток
MIC_ERROR_LIMIT = 3
AMBIENT_MIN = 40.0
AMBIENT_MAX = 1200.0
ABS_THRESHOLD = 120.0
THRESHOLD_K = 2.2

# ============================ СОСТОЯНИЕ ============================

SPEAKING = threading.Event()
_stop_playback = threading.Event()
_queue = queue.Queue()

_stream = None
_stream_lock = threading.Lock()
_stream_opened_at = 0.0
_mic_errors = 0
_mic_silence_run = 0.0
_mic_read_started = 0.0       # когда началось текущее чтение (monotonic)
_mic_last_chunk = 0.0         # когда пришёл последний кусок звука (monotonic)
_mic_reopen_count = 0         # сколько раз оживляли поток (для журнала)
_watchdog_thread = None
# Сторож не закрывает поток сам - он только просит. Закрывает и открывает
# тот поток, который читает звук, между чтениями. Иначе на Windows
# stop() и read() ждут друг друга и слух умирает совсем.
_просьба_обновить = threading.Event()
_запрошенная_причина = [""]

_mixer_ready = False
_ambient = 250.0
_out = None
_out_lock = threading.Lock()
_out_last_use = 0.0
_offline_engine_broken = False

_speak_started_at = 0.0
_listen_banner_shown = False
_last_voice_error = 0.0

# ============================ ОЗВУЧКА: ТЕКСТ ============================

_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"https?://\S+|www\.\S+")
_SYMBOLS = {
    "√": " корень из ", "±": " плюс минус ", "×": " умножить на ",
    "÷": " делить на ", "*": " умножить на ", "/": " делить на ",
    "+": " плюс ", "=": " равно ", "%": " процентов ", "°": " градусов ",
    "№": " номер ", "&": " и ", "@": " собака ", "~": " примерно ",
    "€": " евро ", "$": " долларов ", "₽": " рублей ", "−": " минус ",
}


def clean_for_speech(text):
    if text is None:
        return ""
    out = str(text)
    out = out.replace('\u0301', '')
    out = re.sub(r'\[\d+\]', '', out)
    out = _MD_LINK.sub(r"\1", out)
    out = _URL.sub(" ссылка ", out)
    out = re.sub(r"```.*?```", " ", out, flags=re.DOTALL)
    out = re.sub(r"<[^>]+>", " ", out)
    out = re.sub(r"[\[\]{}|<>#`_*]", " ", out)
    # Запятые в озвучке заставляют Silero делать длинные просодические паузы.
    # Десятичную запятую между цифрами сохраняем.
    out = re.sub(r"(?<!\d),(?!\d)", " ", out)
    # Текстовое двоеточие и точка с запятой не должны добавлять длинную просодию;
    # двоеточие во времени (19:42) сохраняем для преобразования часов.
    out = re.sub(r"(?<!\d):(?!\d)", " ", out)
    out = out.replace(";", " ")
    for bad, good in _SYMBOLS.items():
        out = out.replace(bad, good)
    # Тире-маркеры диапазона не читаем как знак вычитания.
    out = re.sub(r"(?<!\d)(\d+)\s*[–—]\s*(\d+)(?!\d)", r"от \1 до \2", out)
    # Явные диапазоны с единицами: «10-15 минут» -> «от 10 до 15 минут».
    out = re.sub(
        r"(?<!\d)(\d+)\s*-\s*(\d+)(\s*(?:секунд\w*|минут\w*|час\w*|"
        r"дн\w*|недел\w*|месяц\w*|год\w*|лет|гг\.?|градус\w*|"
        r"км|см|мм|кг|м|процент\w*|балл\w*|%))",
        r"от \1 до \2\3", out, flags=re.IGNORECASE)
    # Остальные тире между числами — знак вычитания, с пробелами и без.
    out = re.sub(r"(?<=\d)\s*-\s*(?=\d)", " минус ", out)
    # Порядковые «2-ю», «3-й» не трогаем; отдельный минус перед числом слышен явно.
    out = re.sub(r"(?:(?<=^)|(?<=[\s(]))-\s*(?=\d)", "минус ", out)
    out = re.sub(r"-(?!(?:й|я|е|ю|м|го|му|ой|ей)\b)", " ", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


# ---- фоновый asyncio-цикл для edge-tts (с авто-перезапуском) ----

_loop = None
_loop_lock = threading.Lock()


def _start_loop():
    loop = asyncio.new_event_loop()

    def runner():
        asyncio.set_event_loop(loop)
        try:
            loop.run_forever()
        except Exception:
            pass

    threading.Thread(target=runner, name="tts-loop", daemon=True).start()
    return loop


def _get_loop():
    """Живой цикл. Если поток умер - поднимаем новый (иначе голос пропадал навсегда)."""
    with _loop_lock:
        if _loop is None or _loop.is_closed() or not _loop.is_running():
            return _start_loop()
        return _loop


def _submit(coro):
    try:
        return asyncio.run_coroutine_threadsafe(coro, _get_loop())
    except Exception:
        try:
            coro.close()
        except Exception:
            pass
        return None


_start_loop()

_SENT_END = re.compile(r"(?<![0-9А-ЯЁA-Z])[.!?…]+[\"')\u00bb]*(?=\s|$)")


def _keep_i_with_following_word(text, cut):
    """Не оставляем одиночное «и» в конце TTS-фрагмента: там слышна пауза."""
    prefix = text[:cut].rstrip()
    if not re.search(r"\bи[,;:]?$", prefix, re.IGNORECASE):
        return cut
    following = re.match(r"\s*(\S+)", text[cut:])
    if following:
        return cut + following.end()
    return cut


def _find_cut(text, limit):
    boundary = None
    for match in _SENT_END.finditer(text):
        if match.end() >= MIN_CHUNK_CHARS:
            boundary = match.end()
            break
    # Не режем короткие ответы на крошечные фразы: синтез каждого фрагмента
    # отдельно создаёт слышимую паузу. На границе лимита делим только длинный текст.
    if (boundary is not None and boundary <= limit + SENT_SLACK
            and len(text) >= limit and boundary >= max(MIN_CHUNK_CHARS, limit * 0.55)):
        return _keep_i_with_following_word(text, boundary)
    if len(text) >= limit:
        window = text[:limit]
        for separator in (" — ", " "):
            index = window.rfind(separator)
            if index > MIN_CHUNK_CHARS:
                return _keep_i_with_following_word(text, index + len(separator))
        return _keep_i_with_following_word(text, limit)
    return boundary


def _iter_chunks(source):
    if isinstance(source, str):
        source = [source]
    buffer = ""
    first = True
    for piece in source:
        if not piece:
            continue
        buffer += str(piece)
        while True:
            limit = FIRST_CHUNK_CHARS if first else MAX_CHUNK_CHARS
            cut = _find_cut(buffer, limit)
            if cut is None:
                break
            head, buffer = buffer[:cut], buffer[cut:]
            head = clean_for_speech(head)
            if head:
                first = False
                yield head
    tail = clean_for_speech(buffer)
    if tail:
        yield tail


# ============================ ОЗВУЧКА: СИНТЕЗ ============================

def _voice_error(message):
    """Не засоряем консоль: одно сообщение об ошибке голоса не чаще раза в 15 сек."""
    global _last_voice_error
    now = time.time()
    if now - _last_voice_error > 15.0:
        _last_voice_error = now
        print(f"[Голос] {message}")


# ------------- почему нет звука: честное объяснение -------------
# Самое вредное поведение - промолчать и не сказать почему. Копим
# причины отказа и один раз выводим понятный разбор.

_беды = []
_нет_звука_объявлено = False
_подмена_объявлена = False


def _с_отступом(текст, отступ):
    """Выравнивает продолжение многострочного объяснения."""
    строки = str(текст).splitlines() or [""]
    итог = [строки[0]]
    for строка in строки[1:]:
        итог.append(отступ + строка.strip())
    return "\n".join(итог)


def _запомнить_беду(текст):
    if текст and текст not in _беды:
        _беды.append(текст)


def что_с_голосом():
    """Проверка звукового тракта. Возвращает список проблем (пустой - всё хорошо)."""
    проблемы = []

    try:
        __import__("torch")      # только проверка наличия движка
    except Exception:
        import sys as _sys
        проблемы.append(
            "Нет библиотеки torch - без неё не работает красивый\n"
            "    мужской голос Silero.\n"
            f"    Программа запущена этим Python:\n"
            f"        {_sys.executable}\n"
            "    Важно: если голос вы ставили, но его «нет» - значит,\n"
            "    на компьютере несколько Python, и установка попала\n"
            "    в другой. Запустите ГОЛОС.bat - он поставит движок\n"
            "    именно туда, куда нужно, и запомнит этот Python."
        )
    else:
        if silero_voice is None:
            проблемы.append("Файл silero_voice.py не загрузился - проверьте, что он на месте.")
        else:
            путь = getattr(silero_voice, "MODEL_FILE", "")
            if путь and not os.path.isfile(путь):
                проблемы.append(
                    "Не скачана модель голоса (файл " + os.path.basename(путь) + ").\n"
                    "    Она качается один раз при первом запуске - нужен интернет."
                )
            elif getattr(silero_voice, "_failed", False):
                проблемы.append("Движок Silero не запустился - причина в журнале выше.")

    if np is None:
        проблемы.append("Не установлена библиотека numpy:  pip install numpy")

    if sd is None:
        проблемы.append(
            "Не установлена библиотека sounddevice - программе нечем\n"
            "    выводить звук:  pip install sounddevice"
        )
    else:
        try:
            устройство = sd.query_devices(kind="output")
            if not устройство:
                проблемы.append("Windows не нашла ни одного устройства вывода звука.")
        except Exception as exc:
            проблемы.append(
                "Нет исправного устройства вывода звука (" + str(exc) + ").\n"
                "    Проверьте, что колонки или наушники выбраны в Windows\n"
                "    как устройство по умолчанию."
            )

    return проблемы


def _объявить_что_нет_звука():
    """Вызывается, когда реплику не удалось озвучить ничем."""
    global _нет_звука_объявлено
    if _нет_звука_объявлено:
        _voice_error("реплика снова не прозвучала (причина та же, что выше)")
        return
    _нет_звука_объявлено = True
    проблемы = что_с_голосом() or list(_беды)
    print()
    print("=" * 62)
    print("  НЕТ ЗВУКА: я не смог произнести ответ вслух.")
    print("=" * 62)
    if проблемы:
        for номер, беда in enumerate(проблемы, 1):
            print(f"  {номер}. {_с_отступом(беда, '     ')}")
    else:
        print("  Причину определить не удалось.")
    if _беды:
        print("  Что именно отказало по шагам:")
        for беда in _беды:
            print(f"     - {беда}")
    print()
    print("  Подробная проверка звука одной командой:")
    print("      python ЗВУК.py")
    print("=" * 62)
    print()


def _предупредить_о_подмене():
    """Говорим голосом Windows вместо Silero - предупреждаем один раз."""
    global _подмена_объявлена
    if _подмена_объявлена:
        return
    _подмена_объявлена = True
    print("[Голос] Красивый мужской голос Silero сейчас недоступен, "
          "говорю стандартным голосом Windows.")
    for беда in _беды:
        print(f"        Причина: {беда}")
    print("        Подробная проверка:  python ЗВУК.py")


def _доклад_о_голосе_при_старте():
    """Один раз на старте пишем, каким голосом будем говорить."""
    проблемы = что_с_голосом()
    if not проблемы:
        настройки = {}
        try:
            настройки = silero_voice.current_settings()
        except Exception:
            pass
        диктор = настройки.get("speaker", "eugene")
        версия = getattr(silero_voice, "ВЕРСИЯ", "старая")
        print(f"[Голос] Говорю офлайн-голосом Silero, диктор {диктор}. "
              f"Сборка голоса: {версия}")
        return
    print()
    print("  [!] Внимание: с голосом есть проблемы - ответы могут быть беззвучны.")
    for номер, беда in enumerate(проблемы, 1):
        print(f"      {номер}. {_с_отступом(беда, '         ')}")
    print("      Проверить подробно:  python ЗВУК.py")
    print()


def _make_communicate(text):
    """Создаём Communicate, аккуратно работая со старыми версиями edge-tts."""
    kwargs = {"rate": VOICE_RATE}
    try:
        import inspect
        params = inspect.signature(edge_tts.Communicate.__init__).parameters
    except Exception:
        params = {}
    if TTS_PROXY and "proxy" in params:
        kwargs["proxy"] = TTS_PROXY
    if "connect_timeout" in params:
        kwargs["connect_timeout"] = 8
    if "receive_timeout" in params:
        kwargs["receive_timeout"] = 20
    return edge_tts.Communicate(text, VOICE, **kwargs)


async def _synthesize_once(text):
    audio = bytearray()
    communicate = _make_communicate(text)
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            audio += chunk["data"]
    return bytes(audio) if audio else None


async def _synthesize(text):
    """Синтез нужным голосом с ретраями. Возвращает mp3-байты или None."""
    if edge_tts is None or not text:
        return None
    last_exc = None
    for attempt in range(SYNTH_ATTEMPTS):
        try:
            data = await asyncio.wait_for(
                _synthesize_once(text), timeout=SYNTH_ATTEMPT_TIMEOUT
            )
            if data:
                return data
            last_exc = "пустой ответ сервиса"
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            last_exc = "тайм-аут синтеза"
        except Exception as exc:
            last_exc = exc
        if attempt + 1 < SYNTH_ATTEMPTS:
            await asyncio.sleep(SYNTH_BACKOFF[min(attempt, len(SYNTH_BACKOFF) - 1)])
    _voice_error(f"синтез не удался ({last_exc}), перехожу на резервный голос")
    return None


async def _warmup():
    try:
        await _synthesize("Готов")
    except Exception:
        pass


# ============================ ОЗВУЧКА: ВЫВОД ============================

def _pcm_output():
    global _out, _out_last_use
    if sd is None or miniaudio is None:
        return None
    with _out_lock:
        if _out is None:
            try:
                _out = sd.RawOutputStream(
                    samplerate=TTS_SAMPLE_RATE, channels=1, dtype="int16",
                    blocksize=1024, latency="low",
                )
                _out.start()
            except Exception as exc:
                _voice_error(f"PCM-выход недоступен: {exc}")
                _out = None
        _out_last_use = time.time()
        return _out


def _drop_pcm_output():
    global _out
    with _out_lock:
        stream = _out
        _out = None
    if stream is not None:
        try:
            stream.abort()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass


def _pcm_idle_watch():
    """Освобождаем звуковое устройство в простое - оно любит "протухать" за часы работы."""
    while True:
        time.sleep(5.0)
        try:
            if _out is not None and not SPEAKING.is_set():
                if time.time() - _out_last_use > PCM_IDLE_CLOSE_SEC:
                    _drop_pcm_output()
        except Exception:
            pass


def _decode_mp3(data):
    try:
        decoded = miniaudio.decode(
            data, output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1, sample_rate=TTS_SAMPLE_RATE,
        )
        return decoded.samples.tobytes()
    except Exception as exc:
        _voice_error(f"декодер не справился: {exc}")
        return None


def _play_pcm(data):
    if sd is None or miniaudio is None:
        return False
    raw = _decode_mp3(data)
    if not raw:
        return False
    step = 4096
    # две попытки: если устройство отвалилось, пересоздаём поток и повторяем
    for attempt in range(2):
        stream = _pcm_output()
        if stream is None:
            return False
        try:
            for offset in range(0, len(raw), step):
                if _stop_playback.is_set():
                    _drop_pcm_output()
                    return True
                кусок = raw[offset:offset + step]
                stream.write(кусок)
                _wave_remember(True, кусок)
            global _out_last_use
            _out_last_use = time.time()
            return True
        except Exception as exc:
            _drop_pcm_output()
            if attempt:
                _voice_error(f"ошибка вывода: {exc}")
                return False
            time.sleep(0.05)
    return False


VOLUME = 1.0


def set_volume(value):
    """Громкость 0.2 - 1.0, применяется к следующей фразе."""
    global VOLUME
    try:
        VOLUME = max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        pass
    return VOLUME


def _apply_volume(raw):
    """Масштабирует int16-PCM под текущую громкость."""
    if raw is None or VOLUME >= 0.999:
        return raw
    try:
        import audioop
        return audioop.mul(raw, 2, VOLUME)
    except Exception:
        pass
    try:
        import numpy as np
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) * VOLUME
        return np.clip(samples, -32768, 32767).astype(np.int16).tobytes()
    except Exception:
        return raw


def _play_raw_pcm(raw, rate):
    """Проигрывает готовый int16-PCM (используется офлайн-голосом Silero)."""
    if not raw or sd is None:
        return False
    raw = _apply_volume(raw)
    try:
        stream = sd.RawOutputStream(samplerate=rate, channels=1,
                                    dtype="int16", blocksize=1024)
        stream.start()
    except Exception as exc:
        _voice_error(f"не открыть выход для офлайн-голоса: {exc}")
        return False
    try:
        step = 4096
        for offset in range(0, len(raw), step):
            if _stop_playback.is_set():
                break
            кусок = raw[offset:offset + step]
            stream.write(кусок)
            _wave_remember(True, кусок)
        return True
    except Exception as exc:
        _voice_error(f"ошибка вывода офлайн-голоса: {exc}")
        return False
    finally:
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass


_следующая_попытка_silero = 0.0
ПАУЗА_ПОСЛЕ_СБОЯ = 300.0      # 5 минут: сеть могла просто пропасть


def _дать_silero_второй_шанс():
    """Разовый сбой (пропал интернет) не должен лишать красивого
    голоса до конца сеанса - раз в 5 минут пробуем снова."""
    global _следующая_попытка_silero
    if silero_voice is None:
        return
    if not getattr(silero_voice, "_failed", False):
        return
    сейчас = time.time()
    if сейчас < _следующая_попытка_silero:
        return
    _следующая_попытка_silero = сейчас + ПАУЗА_ПОСЛЕ_СБОЯ
    try:
        silero_voice.сбросить_ошибку()
        print("[Голос] Пробую вернуть красивый мужской голос Silero...")
    except Exception:
        pass


def _speak_silero(text):
    """Мужской офлайн-голос (Silero, диктор eugene). True - реплика обработана."""
    if silero_voice is None:
        _запомнить_беду("модуль silero_voice.py не загрузился")
        return False
    _дать_silero_второй_шанс()
    if not silero_voice.available():
        _запомнить_беду("нет библиотеки torch - офлайн-голос Silero не работает")
        return False
    pcm, rate = silero_voice.synthesize_pcm(text)
    if not pcm:
        _запомнить_беду("Silero не синтезировал звук (подробности выше в журнале)")
        return False
    # Синтез удался. Даже если вывод звука сорвался, на SAPI НЕ уходим -
    # иначе красивый мужской голос подменяется женской Ириной.
    if not _play_raw_pcm(pcm, rate):
        _запомнить_беду("звук синтезирован, но Windows не приняла его на вывод")
        return False
    globals()["_подмена_объявлена"] = False
    return True


def _init_mixer():
    global _mixer_ready
    if _mixer_ready:
        return True
    if pygame is None:
        return False
    try:
        pygame.mixer.init(frequency=TTS_SAMPLE_RATE, size=-16, channels=1, buffer=256)
        _mixer_ready = True
    except Exception as exc:
        _voice_error(f"аудиовыход недоступен: {exc}")
        _mixer_ready = False
    return _mixer_ready


def _play_pygame(data):
    if not _init_mixer():
        return False
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mp3") as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        pygame.mixer.music.load(tmp_path)
        pygame.mixer.music.play()
        deadline = time.time() + MAX_SPEAK_SEC
        while pygame.mixer.music.get_busy() and time.time() < deadline:
            if _stop_playback.is_set():
                pygame.mixer.music.stop()
                break
            time.sleep(0.01)
        return True
    except Exception as exc:
        _voice_error(f"ошибка воспроизведения: {exc}")
        return False
    finally:
        try:
            pygame.mixer.music.unload()
        except Exception:
            pass
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def _play(data):
    if not data:
        return False
    if _play_pcm(data):
        return True
    return _play_pygame(data)


# ---- офлайн-резерв: только если сеть совсем недоступна ----

_MALE_HINTS = ("dmitry", "pavel", "yuri", "artemiy", "maxim", "male", "мужск", "дмитр", "павел")
_FEMALE_HINTS = ("irina", "elena", "svetlana", "female", "ирина", "елена")
_offline_voice_reported = False


def _list_offline_voices():
    """Список доступных SAPI-голосов - удобно посмотреть, что реально есть в системе."""
    try:
        import pyttsx3
        engine = pyttsx3.init()
        result = [(v.name, v.id) for v in engine.getProperty("voices")]
        try:
            engine.stop()
        except Exception:
            pass
        return result
    except Exception as exc:
        print(f"[Голос] Не удалось получить список голосов: {exc}")
        return []


def _pick_offline_voice(engine):
    """Выбираем МУЖСКОЙ голос для резерва. Женскую Ирину берём только как крайний вариант."""
    global _offline_voice_reported
    try:
        voices = list(engine.getProperty("voices"))
    except Exception:
        return None

    def info_of(v):
        gender = ""
        try:
            gender = str(getattr(v, "gender", "") or "")
        except Exception:
            pass
        return f"{getattr(v, 'name', '')} {getattr(v, 'id', '')} {gender}".lower()

    ru_male = ru_any = any_male = fallback = None
    for v in voices:
        info = info_of(v)
        # приоритет - явное пожелание пользователя из ARSENAL_OFFLINE_VOICE
        if OFFLINE_VOICE_HINT and OFFLINE_VOICE_HINT in info:
            return v.id
        is_ru = ("ru" in info) or ("рус" in info)
        is_male = any(h in info for h in _MALE_HINTS)
        is_female = any(h in info for h in _FEMALE_HINTS)
        if is_ru and is_male and ru_male is None:
            ru_male = v.id
        if is_ru and not is_female and ru_any is None:
            ru_any = v.id
        if is_male and any_male is None:
            any_male = v.id
        if is_ru and fallback is None:
            fallback = v.id
        if fallback is None:
            fallback = v.id

    chosen = ru_male or ru_any or any_male or fallback
    if not _offline_voice_reported:
        _offline_voice_reported = True
        if ru_male is None:
            print("[Голос] Русский мужской SAPI-голос в системе не найден - "
                  "резерв будет звучать стандартным голосом Windows. "
                  "Основной голос вернётся, как только заработает сеть.")
    return chosen


def _offline_worker(text, done):
    """Отдельный поток: SAPI требует COM-инициализации и умеет виснуть навсегда."""
    global _offline_engine_broken
    try:
        try:
            import pythoncom  # входит в pywin32, есть не всегда
            pythoncom.CoInitialize()
        except Exception:
            pythoncom = None
        try:
            import pyttsx3
            engine = pyttsx3.init()
            selected_voice = _pick_offline_voice(engine)
            if selected_voice:
                engine.setProperty("voice", selected_voice)
            engine.setProperty("rate", 180)
            engine.say(text)
            engine.runAndWait()
            try:
                engine.stop()
            except Exception:
                pass
        except Exception as exc:
            _offline_engine_broken = True
            if "pyttsx3" in str(exc):
                # pyttsx3 не установлен и не требуется: основной голос - Silero
                pass
            else:
                _voice_error(f"резервный SAPI-голос недоступен: {exc}")
        finally:
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
    finally:
        done.set()


# ============ ГОЛОС WINDOWS: РЕЗЕРВ БЕЗ ЛИШНИХ БИБЛИОТЕК ============
# Раньше резервом был pyttsx3, но его нет в списке библиотек - из-за
# этого при сбое Silero программа просто молчала, не сказав ни слова
# и ничего не написав в журнал. Теперь резерв опирается на то, что
# есть в самой Windows: голосовой движок SAPI.

_sapi_сломан = False
_powershell_сломан = False


def _голос_sapi_по_русски(голос_коллекция):
    """Из голосов Windows выбираем русский, предпочитая мужской."""
    русский_мужской = русский_любой = первый = None
    for индекс in range(голос_коллекция.Count):
        try:
            голос = голос_коллекция.Item(индекс)
            описание = str(голос.GetDescription()).lower()
        except Exception:
            continue
        if первый is None:
            первый = голос
        это_русский = ("rus" in описание) or ("рус" in описание)
        это_женский = any(п in описание for п in _FEMALE_HINTS)
        это_мужской = any(п in описание for п in _MALE_HINTS)
        if OFFLINE_VOICE_HINT and OFFLINE_VOICE_HINT in описание:
            return голос
        if это_русский and это_мужской and русский_мужской is None:
            русский_мужской = голос
        if это_русский and not это_женский and русский_любой is None:
            русский_любой = голос
    return русский_мужской or русский_любой or первый


def _сказать_через_sapi(text):
    """Голосовой движок Windows напрямую через COM (библиотека pywin32)."""
    global _sapi_сломан
    if _sapi_сломан or os.name != "nt":
        return False
    итог = {"ок": False}

    def работа():
        pythoncom = None
        try:
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pythoncom = None
            from win32com.client import Dispatch
            движок = Dispatch("SAPI.SpVoice")
            try:
                голос = _голос_sapi_по_русски(движок.GetVoices())
                if голос is not None:
                    движок.Voice = голос
            except Exception:
                pass
            try:
                движок.Rate = 2          # чуть быстрее обычного
            except Exception:
                pass
            движок.Speak(str(text))
            итог["ок"] = True
        except Exception as exc:
            _запомнить_беду(f"голос Windows (SAPI) не отозвался: {exc}")
        finally:
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    поток = threading.Thread(target=работа, name="tts-sapi", daemon=True)
    поток.start()
    поток.join(OFFLINE_TTS_TIMEOUT)
    if поток.is_alive():
        _voice_error("голос Windows завис, пропускаю реплику")
        return False
    if not итог["ок"]:
        _sapi_сломан = True
    return итог["ок"]


def _сказать_через_powershell(text):
    """Самый последний рубеж: System.Speech через PowerShell.
    Не требует вообще ничего - он встроен в Windows."""
    global _powershell_сломан
    if _powershell_сломан or os.name != "nt":
        return False
    import subprocess
    файл = None
    try:
        безопасный = str(text).replace("'", "''")
        скрипт = (
            "Add-Type -AssemblyName System.Speech\n"
            "$g = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            "$g.Rate = 2\n"
            "try { $g.SelectVoiceByHints('Male', 'Adult', 0, "
            "(New-Object System.Globalization.CultureInfo 'ru-RU')) } catch {}\n"
            f"$g.Speak('{безопасный}')\n"
        )
        with tempfile.NamedTemporaryFile("wb", suffix=".ps1", delete=False) as f:
            f.write("\ufeff".encode("utf-8") + скрипт.encode("utf-8"))
            файл = f.name
        флаги = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        код = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", файл],
            timeout=OFFLINE_TTS_TIMEOUT, creationflags=флаги,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ).returncode
        if код == 0:
            return True
        _запомнить_беду(f"PowerShell не смог озвучить (код {код})")
    except Exception as exc:
        _запомнить_беду(f"запасной голос Windows недоступен: {exc}")
    finally:
        if файл:
            try:
                os.remove(файл)
            except Exception:
                pass
    _powershell_сломан = True
    return False


def _speak_offline(text):
    """Резерв по порядку: Silero (красивый мужской) -> голос Windows (SAPI)
    -> PowerShell. Если не вышло нигде - честно пишем об этом в журнал,
    а не молчим в пустоту."""
    if not text:
        return
    _беды.clear()
    if _speak_silero(text):
        return
    if _сказать_через_sapi(text):
        _предупредить_о_подмене()
        return
    if _сказать_через_powershell(text):
        _предупредить_о_подмене()
        return
    _объявить_что_нет_звука()


# ============================ КОНВЕЙЕР ОЗВУЧКИ ============================

def _apply_address_style(text):
    """Меняем только штатное обращение, не переписываем справочный текст."""
    if str(text).startswith("По данным Википедии"):
        return text
    style = config.get("address_style", "sir")
    if style == "maam":
        return re.sub(r"(?<=,)\s*сэр(?=\s*[,.:;!?]|$)", " мэм", text, flags=re.IGNORECASE)
    if style == "none":
        return re.sub(r",\s*сэр(?=\s*[,.:;!?]|$)", "", text, flags=re.IGNORECASE)
    return text


def _speak_pipeline(source):
    # Сначала собираем полный ответ: одна запись в журнале, а озвучка
    # по-прежнему идёт небольшими последовательными фрагментами.
    parts = []
    try:
        for piece in ([source] if isinstance(source, str) else source):
            if _stop_playback.is_set():
                return
            if piece:
                parts.append(str(piece))
    except Exception as exc:
        print(f"[Голос] Источник текста оборвался: {exc}")
    if _stop_playback.is_set():
        return
    full_text = _apply_address_style("".join(parts).strip())
    if not full_text:
        return
    # Озвученную фразу пишем в журнал ЗАГЛАВНОЙ строкой «СЛУШАЮ: » - см.
    # _важная_строка в console_ui: именно этот вид отбирается для окна.
    # Раньше здесь стояло «[Арсенал] », и строка «К работе готов, сэр.» при
    # запуске до окна не доходила.
    print("СЛУШАЮ: " + re.sub(r"\s+", " ", full_text))
    chunks = _iter_chunks(full_text)
    pending = deque()
    exhausted = False

    def fill():
        nonlocal exhausted
        while not exhausted and len(pending) <= PREFETCH:
            try:
                text = next(chunks)
            except StopIteration:
                exhausted = True
                break
            except Exception as exc:
                print(f"[Голос] Источник текста оборвался: {exc}")
                exhausted = True
                break
            future = None if TTS_MODE == "offline" else _submit(_synthesize(text))
            pending.append((text, future))

    fill()
    while pending:
        if _stop_playback.is_set():
            for _text, future in pending:
                if future is not None:
                    future.cancel()
            return
        text, future = pending.popleft()
        fill()
        data = None
        if future is not None:
            try:
                data = future.result(timeout=SYNTH_TIMEOUT)
            except Exception:
                future.cancel()
                data = None
        if _stop_playback.is_set():
            continue
        if not _play(data):
            _speak_offline(text)
        fill()


def _speech_worker():
    global _speak_started_at
    while True:
        item = _queue.get()
        try:
            if item is None:
                return
            _speak_started_at = time.time()
            SPEAKING.set()
            _stop_playback.clear()
            _speak_pipeline(item)
        except Exception as exc:
            print(f"[Голос] Ошибка в потоке озвучки: {exc}")
        finally:
            _speak_started_at = 0.0
            try:
                _queue.task_done()
            except Exception:
                pass
            if _queue.empty():
                SPEAKING.clear()


def _speak_watchdog():
    """Главная страховка от "программа перестала слышать":
    если SPEAKING завис дольше MAX_SPEAK_SEC - принудительно снимаем флаг."""
    while True:
        time.sleep(2.0)
        try:
            started = _speak_started_at
            if SPEAKING.is_set() and started and time.time() - started > MAX_SPEAK_SEC:
                print("[Голос] Озвучка зависла - сбрасываю состояние.")
                _stop_playback.set()
                _drop_pcm_output()
                SPEAKING.clear()
            elif SPEAKING.is_set() and not started and _queue.empty():
                SPEAKING.clear()
        except Exception:
            pass


threading.Thread(target=_speech_worker, name="tts", daemon=True).start()
threading.Thread(target=_speak_watchdog, name="tts-watchdog", daemon=True).start()
threading.Thread(target=_pcm_idle_watch, name="tts-idle", daemon=True).start()
if TTS_MODE != "offline":
    _submit(_warmup())

_доклад_о_голосе_при_старте()

if silero_voice is not None and silero_voice.available():
    silero_voice.warmup()


def speak(text):
    if text is None:
        return
    if str(text).strip():
        _queue.put(str(text))


def speak_stream(source):
    if source is None:
        return
    if isinstance(source, str):
        speak(source)
        return
    _queue.put(source)


def set_rate(rate):
    global VOICE_RATE
    VOICE_RATE = rate if str(rate).startswith(("+", "-")) else f"+{rate}"


def set_voice(name):
    global VOICE
    if name:
        VOICE = str(name)


def wait_speech_complete(timeout=None):
    # Даже без таймаута не ждём вечно - иначе одна залипшая реплика вешает программу
    limit = MAX_SPEAK_SEC if timeout is None else timeout
    deadline = time.time() + limit
    while (not _queue.empty() or SPEAKING.is_set()) and time.time() < deadline:
        time.sleep(0.02)
    return not SPEAKING.is_set()


def stop_speaking():
    _stop_playback.set()
    while True:
        try:
            _queue.get_nowait()
        except queue.Empty:
            break
        try:
            _queue.task_done()
        except Exception:
            pass
    SPEAKING.clear()


# ============================ МИКРОФОН ============================

# Микрофон: сборка 2026-08-23-mic-2.
MIC_VERSION = "2026-08-25-mic-15"
# ПРАВИЛО, КОТОРОЕ НЕЛЬЗЯ НАРУШАТЬ:
# если пользователь выбрал микрофон в настройках, Арсенал работает ТОЛЬКО
# с ним и никогда, ни при какой беде, не переключается на другой вход.
# Ни на системный, ни на "первый попавшийся". Не стало устройства - честно
# говорим об этом и ждём, пока оно вернётся. Раньше был режим "как в
# Windows": Арсенал сам переоткрывал вход, когда менялся системный
# микрофон, и в настройках оставался выбранный CABLE Output, а слушал он
# уже другое устройство.
# Индексы PortAudio не сохраняем: они могут измениться после перезапуска.
_MIC_RESET_REQUEST = threading.Event()
_mic_system_id = None
_mic_last_system_check = 0.0
_mic_last_warning = 0.0
MIC_SYSTEM_CHECK_SEC = 2.0
MIC_SYSTEM_REOPEN_SEC = 10.0


def _mic_warning(message):
    global _mic_last_warning
    now = time.monotonic()
    if now - _mic_last_warning >= 30 or not _mic_last_warning:
        print("[Слух] " + message)
        _mic_last_warning = now


def _mic_identity(index):
    info = sd.query_devices(index)
    if int(info.get("max_input_channels", 0)) < 1:
        raise RuntimeError("Выбранное устройство не является микрофоном")
    host = sd.query_hostapis(info["hostapi"])["name"]
    return {"name": info["name"], "hostapi": host}


def _is_system_mapper(name, host):
    """Виртуальный вход Windows выбирает текущий системный микрофон при открытии."""
    name, host = str(name).lower(), str(host).lower()
    return ("mme" in host and "mapper" in name) or (
        "directsound" in host and "primary sound capture driver" in name)


def windows_microphone_names():
    """
    Названия микрофонов так, как они записаны в параметрах Windows.

    Windows хранит список устройств записи в реестре (MMDeviceEnumerator):
    именно эти названия человек видит в «Параметры - Звук - Ввод». PortAudio
    (sounddevice) показывает те же устройства, но по-своему: добавляет
    хвосты вида «(VB-Audio Virtual Cable)», дублирует их для MME, WASAPI,
    DirectSound и обрезает длинные имена до 31 знака.

    Здесь возвращаем список оконных имён, чтобы подписать входы знакомыми
    словами. Если реестр прочитать нельзя (не Windows, нет прав) - вернём
    пустой список, и подписи останутся как у PortAudio.
    """
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return []
    CLSID_MMDeviceEnumerator = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
    IID_IMMDeviceEnumerator = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
    eRender, eCapture = 0, 1
    DEVICE_STATE_ACTIVE = 0x00000001

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", wintypes.BYTE * 8)]

    оле = None
    try:
        ole32 = ctypes.windll.ole32
        # Инициализируем COM в однопоточном режиме: окно уже может держать
        # многопоточный режим, тогда просто продолжаем.
        try:
            оле = ole32.CoInitializeEx(None, 0x2)  # APARTMENTTHREADED
        except Exception:
            оле = None

        def guid_from_string(текст):
            гуид = GUID()
            hr = ole32.CLSIDFromString(ctypes.c_wchar_p(текст), ctypes.byref(гуид))
            if hr != 0:
                raise OSError(f"CLSIDFromString: {hr}")
            return гуид

        clsid = guid_from_string(CLSID_MMDeviceEnumerator)
        iid = guid_from_string(IID_IMMDeviceEnumerator)
        указатель = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1,
                                    ctypes.byref(iid), ctypes.byref(указатель))
        if hr != 0 or not указатель:
            return []

        # vtable IMMDeviceEnumerator: 3 метода IUnknown, затем EnumAudioEndpoints
        vtable = ctypes.cast(указатель, ctypes.POINTER(ctypes.POINTER(
            ctypes.c_void_p)))
        EnumAudioEndpoints = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_uint,
            ctypes.POINTER(ctypes.c_void_p))(vtable[0][3])
        коллекция = ctypes.c_void_p()
        if EnumAudioEndpoints(указатель, eCapture, DEVICE_STATE_ACTIVE,
                              ctypes.byref(коллекция)) != 0 or not коллекция:
            return []

        # IMMDeviceCollection: IUnknown(3) + GetCount(3) + Item(4)
        vtable2 = ctypes.cast(коллекция, ctypes.POINTER(ctypes.POINTER(
            ctypes.c_void_p)))
        GetCount = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                      ctypes.POINTER(ctypes.c_uint))(vtable2[0][3])
        Item = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint,
                                  ctypes.POINTER(ctypes.c_void_p))(vtable2[0][4])
        количество = ctypes.c_uint()
        if GetCount(коллекция, ctypes.byref(количество)) != 0:
            return []

        # IPropertyStore нужен, чтобы взять «дружественное» имя устройства
        PKEY_Device_FriendlyName = GUID()
        PKEY_Device_FriendlyName.Data1 = 0xA45C254E
        PKEY_Device_FriendlyName.Data2 = 0xDF1C
        PKEY_Device_FriendlyName.Data3 = 0x4EFD
        PKEY_Device_FriendlyName.Data4 = (ctypes.c_ubyte * 8)(0x80, 0x20,
                                                              0x67, 0xD1,
                                                              0x46, 0xA8,
                                                              0x50, 0xE0)

        имена = []
        for позиция in range(количество.value):
            устройство = ctypes.c_void_p()
            if Item(коллекция, позиция, ctypes.byref(устройство)) != 0 or not устройство:
                continue
            vtable3 = ctypes.cast(устройство, ctypes.POINTER(ctypes.POINTER(
                ctypes.c_void_p)))
            # IMMDevice: IUnknown(3) + Activate(3) + OpenPropertyStore(4)
            OpenPropertyStore = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_void_p))(vtable3[0][4])
            хранилище = ctypes.c_void_p()
            if OpenPropertyStore(устройство, 0, ctypes.byref(хранилище)) != 0                     or not хранилище:
                continue
            vtable4 = ctypes.cast(хранилище, ctypes.POINTER(ctypes.POINTER(
                ctypes.c_void_p)))
            # IPropertyStore: IUnknown(3) + GetCount(3) + GetAt(4) +
            # GetValue(5) + SetValue(6) + Commit(7)
            GetValue = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID),
                ctypes.c_void_p)(vtable4[0][5])

            class PROPVARIANT(ctypes.Structure):
                _fields_ = [("vt", wintypes.WORD),
                            ("wReserved1", wintypes.WORD),
                            ("wReserved2", wintypes.WORD),
                            ("wReserved3", wintypes.WORD),
                            ("данные", ctypes.c_byte * 16)]

            вариант = PROPVARIANT()
            if GetValue(хранилище, ctypes.byref(PKEY_Device_FriendlyName),
                        ctypes.byref(вариант)) == 0 and вариант.vt == 31:  # VT_LPWSTR
                адрес = ctypes.cast(ctypes.byref(вариант, 8),
                                    ctypes.POINTER(ctypes.c_wchar_p))
                имя = адрес.contents.value
                if имя:
                    имена.append(имя)
        return имена
    except Exception:
        return []


def _похожие_имена(имя_portaudio, имена_windows):
    """
    Находит оконные названия, которые соответствуют имени от PortAudio.

    PortAudio для MME показывает «Микрофон (Realtek…)», а Windows - просто
    «Микрофон». Сравниваем по началу и по вхождению слов, без падежей:
    если хотя бы одно слово из оконного имени есть в имени PortAudio,
    считаем это тем же устройством.
    """
    итог = []
    низ = str(имя_portaudio).lower()
    # у MME в конце часто стоит «(Realtek(R) Audio)» - берём основу до скобки
    основа = низ.split("(")[0].strip()
    for имя in имена_windows:
        н = str(имя).lower().strip()
        if not н:
            continue
        # точное вхождение или совпадение основы
        if н == низ or н in низ or (основа and основа == н):
            итог.append(имя)
            continue
        слова = [с for с in н.replace("-", " ").split() if len(с) > 3]
        if слова and all(с in низ for с in слова[:2]):
            итог.append(имя)
    return итог


ПОРЯДОК_ВХОДОВ = ("mme", "windows wasapi", "wdm-ks", "directsound")


def _ранг_входа(host):
    """Чем меньше число, тем охотнее открываем вход этого вида."""
    host = str(host).lower()
    for номер, имя in enumerate(ПОРЯДОК_ВХОДОВ):
        if имя in host:
            return номер
    return len(ПОРЯДОК_ВХОДОВ)


def _заглушка_входа(имя, host=""):
    """
    Настоящий ли это микрофон.

    В PortAudio есть служебные «входы», которых в параметрах Windows нет:
    Microsoft Sound Mapper, Primary Sound Capture Driver. Звука они не дают
    и только путают человека - в системе такого устройства не существует.
    """
    if _is_system_mapper(имя, host):
        return True
    низ = str(имя).lower()
    return "sound mapper" in низ or "primary sound capture" in низ


def list_microphones():
    """
    Список микрофонов для настроек - только те, что есть в системе.

    Главное правило: в списке ровно то, что человек видит в «Параметры -
    Звук - Ввод», и ничего лишнего. Поэтому:
      * служебные заглушки PortAudio (Sound Mapper, Primary Sound Capture)
        не показываем - в системе таких устройств нет, звука с них нет;
      * одно устройство - одна строка, хотя PortAudio отдаёт его несколько
        раз (для MME, WASAPI, DirectSound) и с разными хвостами в названии;
      * подпись берём из Windows, чтобы название совпадало с системным.

    Каждая запись содержит:
      name, hostapi, index  - как в PortAudio (по ним и открываем поток);
      title                 - как это устройство называется в Windows.
    """
    if sd is None:
        raise RuntimeError("Библиотека sounddevice не установлена")
    входы = []
    for index, device in enumerate(sd.query_devices()):
        if int(device.get("max_input_channels", 0)) < 1:
            continue
        host = sd.query_hostapis(device["hostapi"])["name"]
        if _заглушка_входа(device["name"], host):
            continue
        входы.append({"name": device["name"], "hostapi": host, "index": index,
                      "ранг": _ранг_входа(host)})

    оконные = windows_microphone_names()
    if оконные:
        # Собираем список по устройствам Windows: одно устройство - одна
        # строка. Из нескольких входов PortAudio берём самый надёжный.
        итог, видели = [], set()
        for имя in оконные:
            if имя in видели:
                continue
            подходящие = [в for в in входы if _похожие_имена(имя, [в["name"]])]
            if not подходящие:
                continue
            лучший = min(подходящие, key=lambda в: в["ранг"])
            видели.add(имя)
            итог.append({"name": лучший["name"], "hostapi": лучший["hostapi"],
                         "index": лучший["index"], "title": имя})
        if итог:
            return итог

    # Windows недоступна (или список устройств не прочитался): берём то, что
    # даёт PortAudio, но тоже без заглушек и без повторов одного устройства.
    итог, видели = [], set()
    for в in sorted(входы, key=lambda в: (в["name"].lower(), в["ранг"])):
        ключ = (в["name"].lower().split("(")[0].strip() or в["name"].lower())
        if ключ in видели:
            continue
        видели.add(ключ)
        итог.append({"name": в["name"], "hostapi": в["hostapi"],
                     "index": в["index"], "title": в["name"]})
    return итог


def замер_входа(device, длительность=0.6, порог=8.0):
    """
    Проверяет, приходит ли с этого входа настоящий звук.

    Возвращает словарь:
        {"открылся": bool, "уровень": float, "слышит": bool, "беда": str}
    где «слышит» - есть ли в комнате хоть какой-то звук выше шума.

    Нужно, чтобы рядом со списком написать, какой микрофон Арсенал реально
    слышит ПРЯМО СЕЙЧАС, ещё до выбора. Без этого человек выбирает по
    названию и гадает, почему тишина.
    """
    итог = {"открылся": False, "уровень": 0.0, "слышит": False, "беда": ""}
    if sd is None or np is None:
        итог["беда"] = "нет sounddevice"
        return итог
    поток = None
    try:
        поток = sd.InputStream(device=device, samplerate=SAMPLE_RATE,
                               channels=1, dtype="int16", blocksize=CHUNK)
        поток.start()
        итог["открылся"] = True
        куски = max(1, int(длительность / max(CHUNK_SEC, 0.001)))
        максимум = 0.0
        всего = 0.0
        прочитано = 0
        for _ in range(куски):
            блок, _overflow = поток.read(CHUNK)
            громкость = _rms(блок)
            максимум = max(максимум, громкость)
            всего += громкость
            прочитано += 1
        итог["уровень"] = (всего / прочитано) if прочитано else 0.0
        итог["пик"] = максимум
        итог["слышит"] = максимум >= порог
    except Exception as exc:
        итог["беда"] = str(exc)
    finally:
        if поток is not None:
            try:
                поток.stop()
            except Exception:
                pass
            try:
                поток.close()
            except Exception:
                pass
    return итог


def проверить_все_входы(длительность=0.5):
    """
    Замеряет каждый микрофон по очереди и возвращает список записей с
    пометкой «слышит». Используется кнопкой в настройках.
    """
    записи = []
    for пункт in list_microphones():
        результат = замер_входа(пункт["index"], длительность=длительность)
        пункт = dict(пункт)
        пункт.update(результат)
        записи.append(пункт)
    return записи


def _system_input_index():
    """На Windows предпочитаем Sound Mapper, а не устаревший default PortAudio."""
    if os.name != "nt":
        return None
    if sd is None:
        raise RuntimeError("Библиотека sounddevice не установлена")
    found = []
    for index, info in enumerate(sd.query_devices()):
        if int(info.get("max_input_channels", 0)) < 1:
            continue
        host = sd.query_hostapis(info["hostapi"])["name"]
        if _is_system_mapper(info["name"], host):
            found.append((0 if "mme" in host.lower() else 1, index))
    if found:
        return min(found)[1]
    _mic_warning("Системный Sound Mapper не найден. Использую устройство по умолчанию PortAudio; "
                 "если Windows переключит микрофон, может понадобиться перезапуск Арсенала.")
    return None


def _windows_default_microphone_id():
    """Независимо от кэша PortAudio читаем текущее системное устройство Windows."""
    if os.name != "nt":
        return None
    import pythoncom
    from pycaw.pycaw import AudioUtilities
    pythoncom.CoInitialize()
    try:
        # eCapture=1, eMultimedia=1: обычное системное устройство записи.
        enumerator = AudioUtilities.GetDeviceEnumerator()
        device = enumerator.GetDefaultAudioEndpoint(1, 1)
        result = str(device.GetId())
        device = None
        enumerator = None
        return result
    finally:
        pythoncom.CoUninitialize()


def _matching_microphones(identity):
    matches = []
    for index, device in enumerate(sd.query_devices()):
        if device.get("max_input_channels", 0) and device.get("name") == identity.get("name"):
            if sd.query_hostapis(device["hostapi"])["name"] == identity.get("hostapi"):
                matches.append(index)
    return matches


def select_microphone(identity):
    """Выбрать конкретный вход по его имени и аудиосистеме, не меняя Windows."""
    if sd is None:
        raise RuntimeError("Библиотека sounddevice не установлена")
    identity = {"name": identity.get("name", ""), "hostapi": identity.get("hostapi", "")}
    if not identity["name"] or not identity["hostapi"]:
        raise RuntimeError("Не выбран микрофон")
    if _is_system_mapper(identity["name"], identity["hostapi"]):
        raise RuntimeError("Для системного устройства выберите режим Windows")
    matches = _matching_microphones(identity)
    if len(matches) != 1:
        raise RuntimeError("Микрофон недоступен или несколько устройств имеют одинаковое имя и аудиосистему")
    config.set_value("microphone_lock", identity)
    _MIC_RESET_REQUEST.set()  # закрываем поток в потоке чтения, не в Tk
    return identity


def lock_current_microphone():
    """Совместимость: закрепляет текущий реальный вход, если его можно определить."""
    if sd is None:
        raise RuntimeError("Библиотека sounddevice не установлена")
    with _stream_lock:
        index = getattr(_stream, "device", None) if _stream is not None else None
    if index is None:
        index = sd.default.device[0]
    if isinstance(index, (tuple, list)):
        index = index[0]
    if index is None or int(index) < 0:
        raise RuntimeError("Нет доступного микрофона по умолчанию")
    return select_microphone(_mic_identity(int(index)))


def unlock_microphone():
    """Вернуть системный микрофон; не менять системный выбор Windows."""
    config.set_value("microphone_lock", {})
    _MIC_RESET_REQUEST.set()


def _locked_microphone_index():
    identity = config.get("microphone_lock") or {}
    # Если в настройках по ошибке записалась виртуальная заглушка Windows
    # (Sound Mapper / Primary Sound Capture) - считаем, что микрофон не
    # выбран, и работаем как системный вход. Иначе слух пытался бы открыть
    # заглушку и молчал.
    if identity and _is_system_mapper(identity.get("name", ""),
                                      identity.get("hostapi", "")):
        identity = {}
    if not identity:
        return _system_input_index()
    matches = _matching_microphones(identity)
    if len(matches) != 1:
        # Никаких запасных вариантов: пользователь выбрал конкретный вход,
        # и подменять его другим (или системным) Арсенал не имеет права.
        имя = str(identity.get("name", ""))
        if not matches:
            raise RuntimeError(
                f"Микрофон «{имя}» не найден. Арсенал его не подменяет: "
                f"подключите устройство или выберите другое в настройках.")
        raise RuntimeError(
            f"Микрофон «{имя}» найден несколько раз, и нельзя понять, какой "
            f"из них ваш. Арсенал его не подменяет: выберите устройство в "
            f"настройках заново.")
    return matches[0]


_last_mic_open_error = 0.0

def _open_stream():
    global _stream, _stream_opened_at, _mic_errors, _mic_silence_run, _last_mic_open_error
    global _mic_system_id, _mic_last_system_check
    if sd is None:
        return None
    with _stream_lock:
        if _stream is None:
            stream = None
            try:
                system_id = None
                if os.name == "nt" and not (config.get("microphone_lock") or {}):
                    try:
                        system_id = _windows_default_microphone_id()
                    except Exception as exc:
                        _mic_warning("Не удалось отслеживать системный микрофон: " + str(exc) +
                                     ". Буду периодически переоткрывать системный вход.")
                device = _locked_microphone_index()
                # ЗДЕСЬ НИЧЕГО НЕ ЗАКРЕПЛЯЕМ.
                # Прошлая сборка закрепляла "то, что открылось", а открывался
                # системный вход Microsoft Sound Mapper - виртуальная
                # заглушка Windows, а не микрофон. После этого слух переставал
                # открываться совсем: устройство в настройках есть, а звука
                # нет. Закрепляет микрофон только человек - в настройках окна.
                stream = sd.InputStream(
                    device=device, samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=CHUNK
                )
                stream.start()
                _stream = stream
                _stream_opened_at = time.time()
                _mic_errors = 0
                _mic_silence_run = 0.0
                _mic_last_chunk = time.monotonic()
                _просьба_обновить.clear()
                _запрошенная_причина[0] = ""
                _mic_system_id = system_id
                _mic_last_system_check = 0.0
            except Exception as exc:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception as close_exc:
                        print(f"[Слух] Не удалось закрыть поток после сбоя: {close_exc}")
                if time.time() - _last_mic_open_error >= 15:
                    print(f"[Слух] Микрофон недоступен: {exc}")
                    _last_mic_open_error = time.time()
                _stream = None
        return _stream


def reset_microphone(подождать_чтения=True):
    """
    Закрывает поток микрофона БЕЗОПАСНО.

    В чём была беда. На Windows stream.stop() ждёт, пока завершится текущий
    read(). Если закрыть поток, пока в нём идёт чтение (а оно идёт почти
    всегда - слух читает непрерывно), stop() и read() ждут друг друга:
    либо зависание, либо поток умирает и Арсенал перестаёт слышать совсем.

    Поэтому перед закрытием ждём паузу между чтениями (это доли секунды).
    Дольше MIC_READ_TIMEOUT_SEC не ждём: если чтение и правда висит, лучше
    закрыть силой, чем остаться без слуха навсегда.
    """
    global _stream, _mic_silence_run
    # Ждём паузу между чтениями не дольше МИГ (0.5 с): кусок звука - это
    # 30 мс, так что пауза находится почти сразу. Ждать дольше нельзя: слух
    # встанет, а нам нужно оживить его, а не заморозить.
    if подождать_чтения and _mic_read_started:
        предел = time.monotonic() + 0.5
        while _mic_read_started and time.monotonic() < предел:
            time.sleep(0.005)
    with _stream_lock:
        stream = _stream
        _stream = None
        _mic_silence_run = 0.0
    if stream is not None:
        try:
            stream.stop()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass


def _refresh_stream_if_stale():
    """
    Применяет изменения в потоке слуха и обновляет состарившийся поток.

    ВАЖНО: переоткрывается ТО ЖЕ САМОЕ устройство, которое выбрал
    пользователь. Раньше здесь стоял возврат для закреплённого микрофона -
    и поток, умирающий на Windows молча, оставался мёртвым до перезапуска
    программы: Арсенал «переставал слышать» именно выбранным устройством.
    Профилактическое обновление раз в 5 минут как раз это и лечит.
    """
    if _MIC_RESET_REQUEST.is_set():
        _MIC_RESET_REQUEST.clear()
        reset_microphone()
    elif _просьба_обновить.is_set():
        # Сторож заметил, что поток замолчал. Закрываем его ЗДЕСЬ - в потоке
        # слуха, между чтениями, а не из сторожа. Иначе stop() и read()
        # ждут друг друга и слух умирает.
        _просьба_обновить.clear()
        причина = _запрошенная_причина[0] or "поток обновляется"
        _запрошенная_причина[0] = ""
        _мягко_переоткрыть(причина)
    elif _stream is not None and _stream_opened_at:
        if time.time() - _stream_opened_at > MIC_MAX_AGE_SEC:
            _мягко_переоткрыть("прошло больше " +
                               str(int(MIC_MAX_AGE_SEC // 60)) + " минут")


def _мягко_переоткрыть(причина):
    """
    Закрывает и снова открывает поток ТОГО ЖЕ устройства.

    Ничего не выбирает и не переключает: устройство берётся из настроек
    (microphone_lock) - то же самое, что слушали до этого. Нужно только
    чтобы оживить замолчавший поток PortAudio.
    """
    global _mic_reopen_count
    _mic_reopen_count += 1
    закреплён = config.get("microphone_lock") or {}
    имя = закреплён.get("name") or "выбранный микрофон"
    # В журнал пишем только первый раз и потом каждый десятый, чтобы не
    # засорять его одной и той же строкой.
    if _mic_reopen_count == 1 or _mic_reopen_count % 10 == 0:
        print(f"[Слух] Обновляю поток микрофона «{имя}» ({причина}). "
              f"Слушаю то же самое устройство, другое не беру.")
    reset_microphone(подождать_чтения=False)


def обновить_поток_микрофона(причина="поток обновляется"):
    """
    Публичная обёртка: оживить поток ТОГО ЖЕ выбранного микрофона.

    Вызывается из главного цикла, когда слух подряд выдаёт ошибки. Именно
    это возвращает Арсенал «к работе» после сбоя, не меняя устройство.
    """
    _мягко_переоткрыть(причина)


def watch_microphone():
    """
    Сторож микрофона: держит слух живым, НЕ трогая поток из чужого потока.

    Главная ошибка прошлой сборки: сторож закрывал поток сам, а в это время
    в нём шло чтение. На Windows stop() ждёт окончания чтения, а чтение ждёт
    закрытия - поток умирал, и Арсенал вообще переставал слышать.

    Теперь сторож только СТАВИТ ФЛАГ. Открывает и закрывает поток всегда
    тот же поток, который читает звук, - в безопасный момент между чтениями.
    Устройство не меняется никогда: открывается то же самое.
    """
    global _watchdog_thread
    if _watchdog_thread is not None and _watchdog_thread.is_alive():
        return _watchdog_thread

    def цикл():
        while True:
            time.sleep(MIC_WATCHDOG_SEC)
            try:
                if sd is None or _stream is None:
                    continue
                если_говорят = SPEAKING.is_set()
                сейчас = time.monotonic()
                причина = ""
                # 1) поток открыт слишком давно - пора обновить
                if _stream_opened_at and time.time() - _stream_opened_at > MIC_MAX_AGE_SEC:
                    причина = "поток давно открыт"
                # 2) данные не приходят - поток замолчал
                elif (_mic_last_chunk and not если_говорят
                      and сейчас - _mic_last_chunk > MIC_DEAD_SEC):
                    # Сюда попадаем, только если PortAudio перестал отдавать
                    # куски вообще. Обычная тишина в комнате не считается:
                    # она тоже приходит кусками, и отметка обновляется.
                    причина = "перестали приходить данные"
                if причина:
                    # ВАЖНО: не закрываем поток здесь! Только просим поток
                    # слуха сделать это между чтениями.
                    _просьба_обновить.set()
                    _запрошенная_причина[0] = причина
            except Exception:
                pass

    _watchdog_thread = threading.Thread(target=цикл, name="mic-watchdog",
                                        daemon=True)
    _watchdog_thread.start()
    return _watchdog_thread


def _system_microphone_changed():
    """
    Слежение за системным микрофоном Windows.

    Работает ТОЛЬКО если пользователь не выбрал конкретное устройство.
    Если выбрал - возвращаем False сразу: переключать его нельзя ни при
    каких обстоятельствах, даже если Windows сменила устройство по
    умолчанию.
    """
    global _mic_last_system_check, _mic_system_id
    if os.name != "nt" or (config.get("microphone_lock") or {}):
        return False
    now = time.monotonic()
    if now - _mic_last_system_check < MIC_SYSTEM_CHECK_SEC:
        return False
    _mic_last_system_check = now
    try:
        current = _windows_default_microphone_id()
        if _mic_system_id is None:
            # Во время сбоя проверки Windows могла сменить устройство.
            # Один раз переоткрываем mapper, чтобы точно не остаться на старом.
            _mic_system_id = current
            return _stream is not None
        if current != _mic_system_id:
            print("[Слух] Системный микрофон изменился; переоткрываю вход Windows.")
            return True
    except Exception as exc:
        _mic_warning("Не удалось отследить системный микрофон: " + str(exc) +
                     ". Буду периодически переоткрывать системный вход.")
        if _stream_opened_at and time.time() - _stream_opened_at >= MIC_SYSTEM_REOPEN_SEC:
            return True
    return False


def arm_listen_banner():
    """Разрешить повторный показ "Слушаю..." - вызывается после ответа на команду."""
    global _listen_banner_shown
    _listen_banner_shown = False


def _flush(stream):
    try:
        while getattr(stream, "read_available", 0) >= CHUNK:
            stream.read(CHUNK)
    except Exception:
        pass


def _спектр(block):
    """Амплитудный спектр куска: нужен, чтобы отличить речь от шума."""
    if np is None or block is None or not len(block):
        return None, None
    данные = block.astype(np.float32)
    if not данные.any():
        return None, None
    окно = np.hanning(len(данные))
    спектр = np.abs(np.fft.rfft(данные * окно))
    частоты = np.fft.rfftfreq(len(данные), 1.0 / SAMPLE_RATE)
    return спектр, частоты


def _плоскость_спектра(спектр):
    """
    «Ровность» спектра: у шума близко к 1, у речи сильно меньше.

    Именно поэтому шум вентилятора или шипение не считаются речью, хотя по
    громкости могут быть громче тихого голоса.
    """
    положительные = спектр[спектр > 1e-6]
    if not len(положительные):
        return 1.0
    среднее = float(np.mean(положительные))
    if среднее <= 0:
        return 1.0
    return float(np.exp(np.mean(np.log(положительные))) / среднее)


def _речевой_блок(block, level=0.0):
    """
    Похож ли кусок на человеческую речь, а не на шум.

    Речь: энергия сосредоточена в 200-3600 Гц и спектр «пиками», а не ровный.
    Это позволяет ловить тихую речь рядом с микрофоном и не просыпаться от
    вентилятора, холодильника и шипения.
    """
    if np is None or level <= 0:
        return False
    try:
        спектр, частоты = _спектр(block)
        if спектр is None:
            return False
        всего = float(спектр.sum())
        if всего <= 0:
            return False
        речевая_полоса = float(спектр[(частоты >= 200) & (частоты <= 3600)].sum())
        доля = речевая_полоса / всего
        ровность = _плоскость_спектра(спектр[(частоты >= 80) & (частоты <= 7000)])
        # у речи доля в речевой полосе высокая, а спектр неровный
        return доля >= 0.55 and ровность <= 0.62
    except Exception:
        return False


def _запомнить_уровень_микрофона(block):
    """
    Живой уровень микрофона для ползунка в окне.

    Раньше уровень обновлялся только внутри цикла слуха, и ползунок «стоял»,
    как только Арсенал начинал думать или говорить. Теперь его обновляет сам
    читатель микрофона, поэтому ползунок показывает всё, что происходит у
    входа, как в диктофоне.
    """
    if not _wave_enabled or np is None or block is None:
        return
    уровень = _rms(block)
    _wave_samples[False] = (time.monotonic(), уровень)
    пол = _шумовой_пол[0] * 0.985 + уровень * 0.015
    _шумовой_пол[0] = min(1200.0, max(25.0, пол))


def _rms(block):
    data = block.astype(np.float32)
    return float(np.sqrt(np.mean(np.square(data))) if data.size else 0.0)


# ================= ИНДИКАТОР УРОВНЯ ЗВУКА =================
# Окно рисует волну по этим двум функциям. В сборке слуха их не было, а
# console_ui ищет их через hasattr: не нашёл - просто не рисует волну.
# Добавлено, чтобы возврат слуха не отнимал индикатор.
_wave_enabled = False
_wave_samples = {False: (0.0, 0.0), True: (0.0, 0.0)}


def set_wave_enabled(enabled):
    """Включить/выключить индикатор. Окно зовёт это при сворачивании."""
    global _wave_enabled
    _wave_enabled = bool(enabled)
    if not _wave_enabled:
        _wave_samples.update({False: (0.0, 0.0), True: (0.0, 0.0)})


_шумовой_пол = [40.0]


def wave_level(speaking):
    """
    Уровень 0..1 для волны. Говорим - по выводу, слушаем - по микрофону.

    Шкала подстраивается под шум в комнате: тихая речь рядом с микрофоном
    видна так же хорошо, как громкая. Поэтому ползунок и «фиксирует всю речь».
    """
    stamp, level = _wave_samples[speaking]
    if not _wave_enabled or time.monotonic() - stamp > 0.25:
        return 0.0
    if speaking:
        floor, span = 30.0, 4200.0
    else:
        floor = max(40.0, _шумовой_пол[0] * 1.15)
        span = max(700.0, _шумовой_пол[0] * 9.0)
    return min(1.0, (max(0.0, level - floor) / span) ** 0.5)


def _wave_remember(speaking, raw):
    """Запомнить уровень очередного куска PCM16 для волны."""
    if not _wave_enabled or np is None or not raw or len(raw) % 2:
        return
    _wave_samples[speaking] = (time.monotonic(), _rms(np.frombuffer(raw, dtype="<i2")))


# ================= ПОСТОЯННЫЙ ЧИТАТЕЛЬ МИКРОФОНА =================
#
# Почему так. Раньше звук читался прямо в цикле слуха: пока шло распознавание
# (Vosk, 1-2 секунды), микрофон никто не читал. PortAudio копил звук, буфер
# переполнялся, поток в конце концов отваливался - и через какое-то время
# Арсенал переставал слышать совсем, хотя микрофон исправен.
#
# Теперь микрофон читает отдельный постоянный поток. Он никогда не
# останавливается: даже если распознавание задумалось, звук продолжает
# вычитываться, а старое просто выбрасывается. Если чтение оборвалось -
# этот же поток сам открывает ТО ЖЕ устройство заново.

_mic_reader = None
_mic_overflow = 0


class ЧитательМикрофона:
    """Читает микрофон непрерывно и складывает свежие куски в очередь."""

    def __init__(self, размер=120):
        import queue as _queue
        self.очередь = _queue.Queue(maxsize=размер)
        self.поток = None
        self.стоп = threading.Event()

    # ---- запуск ----
    def запустить(self):
        if self.поток is not None and self.поток.is_alive():
            return self.поток
        self.стоп.clear()
        self.поток = threading.Thread(target=self._цикл, name="mic-reader",
                                      daemon=True)
        self.поток.start()
        return self.поток

    def жив(self):
        return self.поток is not None and self.поток.is_alive()

    # ---- работа ----
    def _цикл(self):
        global _stream, _mic_errors, _mic_last_chunk, _mic_read_started
        global _mic_overflow
        while not self.стоп.is_set():
            try:
                поток = _open_stream()
            except Exception:
                поток = None
            if поток is None:
                time.sleep(0.5)
                continue
            try:
                while not self.стоп.is_set():
                    # Просьбы о переоткрытии выполняет ИМЕННО этот поток:
                    # между чтениями, когда поток закрывать безопасно.
                    if _просьба_обновить.is_set() or _MIC_RESET_REQUEST.is_set():
                        raise _НужноОбновить()
                    _mic_read_started = time.monotonic()
                    начало_чтения = _mic_read_started
                    блок, переполнение = поток.read(CHUNK)
                    _mic_read_started = 0.0
                    _mic_last_chunk = time.monotonic()
                    # Если драйвер отдал кусок мгновенно (бывает у «виртуальных»
                    # входов), не крутимся вхолостую: ждём остаток куска.
                    остаток = CHUNK_SEC - (time.monotonic() - начало_чтения)
                    if остаток > 0.005:
                        time.sleep(остаток)
                    if переполнение:
                        _mic_overflow += 1
                    # Ползунок в окне показывает микрофон всё время, а не
                    # только пока идёт запись команды.
                    _запомнить_уровень_микрофона(блок)
                    # Старое выбрасываем: слух должен слышать СЕЙЧАС.
                    while self.очередь.full():
                        try:
                            self.очередь.get_nowait()
                        except Exception:
                            break
                    try:
                        self.очередь.put_nowait(блок)
                    except Exception:
                        pass
            except _НужноОбновить:
                _mic_read_started = 0.0
                _просьба_обновить.clear()
                _MIC_RESET_REQUEST.clear()
                self.очистить()
                _закрыть_поток_читателем()
            except Exception as exc:
                _mic_read_started = 0.0
                _mic_errors += 1
                if _mic_errors <= MIC_ERROR_LIMIT:
                    print(f"[Слух] Поток микрофона оборвался: {exc}. "
                          f"Открываю тот же вход заново.")
                _закрыть_поток_читателем()
                time.sleep(0.2)

    # ---- для слуха ----
    def получить(self, таймаут=0.5):
        """Следующий кусок звука или None, если за таймаут ничего не пришло."""
        try:
            return self.очередь.get(timeout=таймаут)
        except Exception:
            return None

    def очистить(self):
        """Выбрасывает накопленное: после паузы старое эхо не нужно."""
        while True:
            try:
                self.очередь.get_nowait()
            except Exception:
                return


class _НужноОбновить(Exception):
    """Внутренний сигнал: пора закрыть поток и открыть его заново."""


def _закрыть_поток_читателем():
    """Закрывает поток из потока-читателя: здесь это безопасно."""
    global _stream
    with _stream_lock:
        поток = _stream
        _stream = None
    if поток is None:
        return
    try:
        поток.stop()
    except Exception:
        pass
    try:
        поток.close()
    except Exception:
        pass


def _стартовать_читателя():
    """Поднимает постоянный читатель микрофона (один раз)."""
    global _mic_reader
    if _mic_reader is None:
        _mic_reader = ЧитательМикрофона()
    if not _mic_reader.жив():
        _mic_reader.запустить()
        print("[Слух] Микрофон читается постоянно: слух не замирает, даже "
              "пока идёт распознавание.")
    return _mic_reader


def _остановить_читателя():
    """
    Останавливает постоянный читатель микрофона.

    Нужно при закрытии программы и в проверках: там микрофон подменяется
    «игрушечным», и старый читатель с настоящим устройством уже не нужен.
    """
    global _mic_reader
    читатель = _mic_reader
    _mic_reader = None
    if читатель is not None:
        try:
            читатель.стоп.set()
        except Exception:
            pass
    return читатель


def listen_command(max_duration=MAX_DURATION, silence_limit=None, quiet=False):
    global _ambient, _mic_errors, _mic_silence_run, _listen_banner_shown
    global _mic_read_started, _mic_last_chunk
    # wav подключается лениво (см. _wavfile), поэтому проверять его здесь
    # как wav is None нельзя: программа решила бы, что слух недоступен,
    # и молча выходила из каждого цикла.
    if sd is None or sr is None or np is None:
        time.sleep(0.5)
        return ""

    # Пауза конца фразы берётся из настроек: раньше значение из окна
    # («Обычно», «Быстро», «Очень быстро») не читалось вообще, и слух
    # всегда ждал 1,05 с. Теперь выбор в окне действительно работает.
    if silence_limit is None:
        try:
            silence_limit = config.phrase_pause()
        except Exception:
            silence_limit = SILENCE_LIMIT

    # Ждём конца озвучки, но не бесконечно. Если Арсенал молчит - не ждём
    # ни одного лишнего шага: каждая десятая секунды здесь видна на глаз.
    if SPEAKING.is_set():
        wait_deadline = time.time() + SPEAK_WAIT_LIMIT
        while SPEAKING.is_set() and time.time() < wait_deadline:
            time.sleep(0.02)
        if SPEAKING.is_set():
            # озвучка залипла - сбрасываем и слушаем дальше
            stop_speaking()
        time.sleep(0.05)

    _refresh_stream_if_stale()
    читатель = _стартовать_читателя()
    if читатель is None:
        time.sleep(1.0)
        return ""
    # Очередь очищаем: слух должен слышать то, что говорят СЕЙЧАС, а не
    # то, что накопилось, пока Арсенал отвечал.
    читатель.очистить()

    if not quiet and not _listen_banner_shown:
        print("Слушаю...")
        _listen_banner_shown = True

    frames, pre_buffer = [], []
    pre_len = max(1, int(PRE_BUFFER_SEC / CHUNK_SEC))
    voice_started = False
    silence = 0.0
    elapsed = 0.0
    voiced = 0.0
    heard_any_signal = False
    release = max(ABS_THRESHOLD * 0.55, ABS_THRESHOLD * 0.5)

    while elapsed < max_duration:
        if SPEAKING.is_set():
            return ""
        if _MIC_RESET_REQUEST.is_set():
            # Поток переоткроет читатель - он это делает безопасно.
            _просьба_обновить.set()
            return ""
        if not voice_started and _system_microphone_changed():
            _просьба_обновить.set()
            return ""
        block = читатель.получить(0.5)
        if block is None:
            # Звук не пришёл за полсекунды. Читатель уже сам разбирается
            # (открывает вход заново), а мы просто ждём дальше - слух
            # НЕ выключается и НЕ возвращает «не слышу» навсегда.
            elapsed += 0.5
            continue
        elapsed += CHUNK_SEC
        level = _rms(block)
        if _wave_enabled and not SPEAKING.is_set():
            _wave_samples[False] = (time.monotonic(), level)
        if level > 5.0:
            heard_any_signal = True

        # шумовой порог держим в разумных границах, иначе он уползает вверх
        # и через час программа "глохнет"
        threshold = max(min(_ambient, AMBIENT_MAX) * THRESHOLD_K, ABS_THRESHOLD)

        if not voice_started:
            _ambient = _ambient * 0.92 + level * 0.08
            if _ambient < AMBIENT_MIN:
                _ambient = AMBIENT_MIN
            elif _ambient > AMBIENT_MAX:
                _ambient = AMBIENT_MAX
            pre_buffer.append(block)
            if len(pre_buffer) > pre_len:
                pre_buffer.pop(0)
            # Начало речи: громко ИЛИ тихо, но это точно голос, а не шум.
            # Так ловится тихая речь рядом с микрофоном, а вентилятор и
            # шипение по-прежнему не запускают запись.
            громко = level > threshold
            тихая_речь = level > threshold * 0.45 and _речевой_блок(block, level)
            if громко or тихая_речь:
                voice_started = True
                frames.extend(pre_buffer)
                frames.append(block)
                pre_buffer.clear()
                silence = 0.0
                voiced = CHUNK_SEC
                # Окончания слов тише начала: держим запись по мягкому порогу,
                # иначе «открой» превращается в «откр».
                release = max(ABS_THRESHOLD * 0.55, threshold * 0.5)
        else:
            frames.append(block)
            if level > release or (level > release * 0.7 and _речевой_блок(block, level)):
                silence = 0.0
                voiced += CHUNK_SEC
            else:
                silence += CHUNK_SEC
                if silence >= silence_limit:
                    break

    # Детектор "мёртвого" устройства: сплошной цифровой ноль -> переоткрыть
    if heard_any_signal:
        _mic_silence_run = 0.0
    else:
        _mic_silence_run += elapsed
        if _mic_silence_run >= MIC_DEAD_SEC:
            # Это НЕ переключение устройства: открываем заново ТОТ ЖЕ вход
            # (бывает, что поток отвалился, а устройство исправно). Выбранный
            # микрофон не меняем никогда.
            if config.get("microphone_lock") or {}:
                имя = (config.get("microphone_lock") or {}).get("name", "выбранный")
                print(f"[Слух] От микрофона «{имя}» идёт тишина. Открываю заново "
                      f"тот же самый вход - другой микрофон Арсенал не берёт. "
                      f"Если речи не слышно, проверьте уровень и доступ к "
                      f"микрофону в Windows.")
            else:
                print("[Слух] От микрофона идёт тишина: проверяю подключение и заново открываю вход. "
                      "Если не слышно речь, проверьте уровень и доступ к микрофону в Windows.")
            # Поток закрываем ЗДЕСЬ, после цикла чтения - это безопасно.
            # Раньше стоял вызов из середины разбора, и чтение обрывалось.
            _мягко_переоткрыть("от устройства идёт одна тишина")
            _ambient = 250.0
            _mic_silence_run = 0.0

    if not frames or voiced < MIN_SPEECH_SEC:
        return ""

    try:
        audio_np = np.concatenate(frames, axis=0)
        wav_buffer = io.BytesIO()
        wavfile = _wavfile()
        if wavfile is None:
            # Без scipy распознать нельзя, но и молчать об этом не годится:
            # раньше программа просто ничего не слышала без объяснений.
            global _warned_no_scipy
            if not _warned_no_scipy:
                _warned_no_scipy = True
                print("[Слух] Нет библиотеки scipy - распознавание речи не работает. "
                      "Установите: pip install scipy (или запустите УСТАНОВКА.bat).")
            return ""
        wavfile.write(wav_buffer, SAMPLE_RATE, audio_np)
        wav_buffer.seek(0)
        recognizer = sr.Recognizer()
        recognizer.dynamic_energy_threshold = False
        # Сетевое распознавание не должно надолго блокировать слух.
        recognizer.operation_timeout = 6
        with sr.AudioFile(wav_buffer) as source:
            audio = recognizer.record(source)
    except Exception as exc:
        print(f"[Слух] Не удалось подготовить аудио: {exc}")
        return ""

    return исправить_услышанное(_recognize_bilingual(recognizer, audio))


_last_recognition_warning = 0.0
_warned_no_scipy = False


def _google_alternatives(response):
    """Извлекает варианты транскрипции из ответа Google SpeechRecognition."""
    if isinstance(response, str):
        return [(response.strip(), None, 0)] if response.strip() else []
    if isinstance(response, (list, tuple)):
        raw = response
    elif isinstance(response, dict):
        raw = response.get("alternative") or response.get("alternatives") or []
    else:
        return []
    candidates = []
    for index, item in enumerate(raw):
        if isinstance(item, str):
            text, confidence = item.strip(), None
        elif isinstance(item, dict):
            text = str(item.get("transcript") or item.get("text") or "").strip()
            confidence = item.get("confidence")
            try:
                confidence = float(confidence) if confidence is not None else None
            except (TypeError, ValueError):
                confidence = None
        else:
            continue
        if text:
            candidates.append((text, confidence, index))
    return candidates


def _score_google_candidate(text, confidence, index, language):
    """Ранжирует только исходные гипотезы ASR; сам запрос не переписывает."""
    score = (confidence * 2.0) if confidence is not None else 0.0
    has_cyrillic = bool(re.search(r"[А-Яа-яЁё]", text))
    if language == "ru-RU" and has_cyrillic:
        score += 0.12
    elif language == "en-US" and not has_cyrillic:
        score += 0.08

    # Если одно из прочтений содержит слово активации, слегка предпочитаем его:
    # важнее уверенность сервиса, но не теряем команду из-за неверного top-1.
    try:
        wake_words = config.wake_variants()
    except Exception:
        wake_words = ("арсенал",)
    normalized = re.sub(r"[^а-яa-z0-9ё ]", " ", text.lower().replace("ё", "е"))
    words = set(normalized.split())
    normalized_wakes = {str(word).lower().replace("ё", "е") for word in wake_words}
    if words & normalized_wakes:
        score += 0.18

    # Небольшой бонус командам; не подменяем содержание и не создаём действие.
    if re.search(r"\b(открой|запусти|включи|выключи|закрой|поставь|останови|"
                 r"найди|покажи|скажи|расскажи|создай|удали|отмени|перезагрузи)\w*\b",
                 normalized):
        score += 0.035
    return score - index * 0.001


def _best_google_result(response, language="ru-RU"):
    candidates = _google_alternatives(response)
    if not candidates:
        return "", None
    text, confidence, _index = max(
        candidates,
        key=lambda item: _score_google_candidate(item[0], item[1], item[2], language))
    return text, confidence


def _best_google_transcript(response, language="ru-RU"):
    return _best_google_result(response, language)[0]


# ================= ВЫБОР РАСПОЗНАВАТЕЛЯ РЕЧИ =================
#
# Раньше распознавание шло только через Google - значит без интернета Арсенал
# глох полностью (в журнале было «recognition connection failed»). Теперь
# есть два распознавателя и три режима:
#   auto    - есть интернет: Google (точнее); нет интернета: офлайн (Vosk);
#   google  - только Google, как раньше;
#   offline - только офлайн, интернет не нужен вообще.
# Сами КОМАНДЫ (открыть программу, файл, папку) разбираются локально и без
# интернета работают всегда - сеть нужна только распознавателю и нейросети.

# Переключает ТОЛЬКО человек, в настройках окна. Автоматического
# переключения нет: какой распознаватель выбран, тем Арсенал и слушает.
РЕЖИМЫ_РАСПОЗНАВАНИЯ = {
    "google": "Google (нужен интернет)",
    "offline": "Офлайн (без интернета)",
}

# Где ищем модель Vosk: папка model рядом с программой или скачанная модель.
ПАПКИ_МОДЕЛИ_ОФЛАЙН = ("model", "vosk-model-ru", "vosk-model-small-ru-0.22",
                       "vosk-model-small-ru")

# Английская модель нужна из-за названий программ. Русская модель
# физически не может написать «MediaJet»: она слышит «мине держит».
# Поэтому слушаем двумя моделями сразу: русская ловит команду, английская -
# название программы с этого компьютера.
ПАПКИ_МОДЕЛИ_АНГЛ = ("model-en", "vosk-model-en", "vosk-model-small-en-us-0.15",
                     "vosk-model-small-en-us")

_модель_офлайн = None
_модель_офлайн_беда = ""
_движок_сейчас = "google"
_сеть_проверялась = 0.0
_сеть_есть = True
ПРОВЕРКА_СЕТИ_СЕК = 20.0


def текущий_распознаватель():
    """Каким распознавателем Арсенал слушает прямо сейчас."""
    return _движок_сейчас


def режим_распознавания():
    """
    Что выбрано человеком в настройках: google или offline.

    Значение «auto» из прошлой сборки больше не используется: если оно
    осталось в настройках, считаем его Google - как было всегда.
    """
    try:
        import config as _cfg
        режим = str(_cfg.get("speech_engine") or "google").strip().lower()
    except Exception:
        режим = "google"
    return режим if режим in РЕЖИМЫ_РАСПОЗНАВАНИЯ else "google"


def папка_модели_офлайн():
    """Путь к модели Vosk, если она уже лежит рядом с программой."""
    здесь = os.path.dirname(os.path.abspath(__file__))
    for имя in ПАПКИ_МОДЕЛИ_ОФЛАЙН:
        путь = os.path.join(здесь, имя)
        if os.path.isdir(путь) and os.listdir(путь):
            return путь
    return None


def папка_модели_англ():
    """Путь к английской модели Vosk, если она уже скачана."""
    здесь = os.path.dirname(os.path.abspath(__file__))
    for имя in ПАПКИ_МОДЕЛИ_АНГЛ:
        путь = os.path.join(здесь, имя)
        if os.path.isdir(путь) and os.listdir(путь):
            return путь
    return None


def офлайн_готов():
    """
    Можно ли слушать без интернета. Возвращает (готов, пояснение).

    Нужны две вещи: библиотека vosk и скачанная модель русского языка.
    """
    try:
        import vosk  # noqa: F401
    except Exception:
        return False, "не установлена библиотека vosk"
    if not папка_модели_офлайн():
        return False, "не скачана модель русского языка"
    return True, "готов"


def офлайн_готов_англ():
    """Скачана ли английская модель: она узнаёт названия программ."""
    if not папка_модели_англ():
        return False, "не скачана английская модель (названия программ)"
    return True, "готов"


def _интернет_есть(заново=False):
    """
    Быстрая проверка связи с интернетом.

    Спрашиваем два адреса по очереди: если хоть один отвечает - интернет
    есть. Результат держим 20 секунд, чтобы не тормозить слух проверками.
    """
    global _сеть_есть, _сеть_проверялась
    сейчас = time.monotonic()
    if (not заново and _сеть_проверялась
            and сейчас - _сеть_проверялась < ПРОВЕРКА_СЕТИ_СЕК):
        return _сеть_есть
    есть = False
    for адрес in (("8.8.8.8", 53), ("77.88.8.8", 53)):
        try:
            import socket
            соединение = socket.create_connection(адрес, timeout=1.2)
            соединение.close()
            есть = True
            break
        except Exception:
            continue
    _сеть_проверялась = сейчас
    if есть != _сеть_есть:
        _сеть_есть = есть
        print("[Слух] Интернет " + ("вернулся - снова слушаю Google." if есть else
                                    "пропал - перешёл на офлайн-распознавание. "
                                    "Команды на компьютере работают как обычно."))
    return _сеть_есть


_модель_англ = None


def _загрузить_модель_англ():
    """Английская модель: нужна для названий программ латиницей."""
    global _модель_англ
    if _модель_англ is not None:
        return _модель_англ
    путь = папка_модели_англ()
    if not путь:
        return None
    try:
        from vosk import Model, SetLogLevel
        try:
            SetLogLevel(-1)
        except Exception:
            pass
        _модель_англ = Model(путь)
        print("[Слух] Английская модель готова: названия программ будут "
              "узнаваться как есть.")
        return _модель_англ
    except Exception as сбой:
        print(f"[Слух] Английская модель не запустилась: {сбой}")
        return None


def _загрузить_модель_офлайн():
    """Загружает модель Vosk один раз и держит в памяти (это долго, ~2-3 с)."""
    global _модель_офлайн, _модель_офлайн_беда
    if _модель_офлайн is not None:
        return _модель_офлайн
    путь = папка_модели_офлайн()
    if not путь:
        _модель_офлайн_беда = "не скачана модель русского языка"
        return None
    try:
        from vosk import Model, SetLogLevel
        try:
            SetLogLevel(-1)     # иначе Vosk засоряет журнал строками LOG
        except Exception:
            pass
        _модель_офлайн = Model(путь)
        print("[Слух] Офлайн-распознаватель готов (модель: " +
              os.path.basename(путь) + ").")
        return _модель_офлайн
    except Exception as сбой:
        _модель_офлайн_беда = str(сбой)
        print(f"[Слух] Офлайн-распознаватель не запустился: {сбой}")
        return None


def _одна_жалоба(текст):
    """Одна и та же жалоба не чаще раза в 30 секунд."""
    global _last_recognition_warning
    сейчас = time.monotonic()
    if (not _last_recognition_warning
            or сейчас - _last_recognition_warning >= 30):
        _last_recognition_warning = сейчас
        print("[Слух] " + текст)


def _recognize_google_phrase(recognizer, audio):
    """Google: русский, затем английский. Ошибки отдаём наверх."""
    ошибки = []
    for language in ("ru-RU", "en-US"):
        try:
            try:
                response = recognizer.recognize_google(
                    audio, language=language, show_all=True)
            except TypeError:
                response = recognizer.recognize_google(audio, language=language)
            text, _confidence = _best_google_result(response, language)
            if text and (language != "ru-RU" or re.search(r"[А-Яа-яЁё]", text)):
                return text.strip()
        except Exception as exc:
            # sr.UnknownValueError - «речь не разобрана», не беда связи.
            if sr is not None and isinstance(exc, sr.UnknownValueError):
                # Это не беда связи: человек просто молчал или шумел.
                continue
            ошибки.append(str(exc) or type(exc).__name__)
    if ошибки:
        raise RuntimeError(ошибки[0])
    return ""


# Слова, которые человек говорит Арсеналу чаще всего. Если дать их Vosk
# списком («грамматика»), он выбирает слова только из списка - и ошибается
# в разы реже: «украины» больше не путается с «украшением», а «макс» с
# «макетом». Список собирается из команд и названий программ на компьютере.
СЛОВА_КОМАНД = (
    "арсенал", "открой", "открыть", "закрой", "закрыть", "запусти", "запустить",
    "включи", "включить", "выключи", "выключить", "найди", "найти", "покажи",
    "сверни", "разверни", "переключи", "перейди", "поставь", "убери", "верни",
    "таймер", "будильник", "напомни", "отмени", "отмена", "стоп", "молчи",
    "тихо", "громче", "тише", "громкость", "пауза", "продолжи", "дальше",
    "назад", "следующий", "предыдущий", "трек", "песню", "музыку", "плей",
    "пожалуйста", "подтверждаю", "да", "нет", "работа", "автоматизация",
    "время", "который", "час", "погода", "погоду", "градусов", "число",
    "дата", "день", "недели", "токены", "токенов", "осталось", "корзину",
    "очисти", "создай", "папку", "файл", "документ", "заметку", "параметры",
    "настройки", "браузер", "интернет", "проводник", "загрузки", "документы",
    "рабочий", "стол", "рабочем", "столе", "яндекс", "тему", "светлую",
    "тёмную", "темную", "смени", "скажи", "расскажи", "подробнее", "новости",
    "спасибо", "привет", "как", "дела", "что", "такое", "кто", "такой",
    "сколько", "почему", "где", "когда", "открой", "сайт", "страницу",
)

_словарь_кэш = {"когда": 0.0, "слова": []}
СЛОВАРЬ_ОБНОВЛЯТЬ_СЕК = 30.0


def словарь_распознавания():
    """
    Слова и названия программ для точного офлайн-распознавания.

    Обновляется раз в полминуты: человек ставит новую программу - и она
    сразу попадает в словарь, без перезапуска Арсенала.
    """
    сейчас = time.monotonic()
    if _словарь_кэш["слова"] and сейчас - _словарь_кэш["когда"] < СЛОВАРЬ_ОБНОВЛЯТЬ_СЕК:
        return _словарь_кэш["слова"]
    слова = set(СЛОВА_КОМАНД)
    # Свои варианты слова-активатора (вкладка «Слова») обязательно в словарь:
    # иначе офлайн-модель слышит «арселал» как «апельсин» и activation теряется.
    try:
        слова.update(str(вариант).lower().replace("ё", "е")
                     for вариант in config.wake_variants() if вариант)
    except Exception:
        pass
    # Частые слова-заикания: пусть модель лучше ставит их, чем «арсенал».
    слова.update({"так", "ну", "э", "эй", "слушай", "короче", "окей", "вот"})
    try:
        import indexer
        # Фразы целиком: «открой медиа джет». Так Vosk узнаёт названия
        # программ, которые слышатся по-русски, а пишутся латиницей.
        фразы = getattr(indexer, "фразы_для_словаря", None)
        if callable(фразы):
            слова.update(фразы())
        слова_приложений = getattr(indexer, "имена_для_словаря", None)
        if callable(слова_приложений):
            слова.update(слова_приложений())
    except Exception:
        pass
    слова = sorted({слово for слово in слова if слово and len(слово) >= 2})
    _словарь_кэш["когда"] = сейчас
    _словарь_кэш["слова"] = слова
    return слова


def _оценка_фразы(текст):
    """
    Насколько фраза похожа на команду Арсеналу.

    Нужно, чтобы выбрать лучший вариант распознавания: где есть глагол
    команды и название программы с этого компьютера - тот и берём.
    """
    if not текст:
        return -1.0
    низ = " " + текст.lower() + " "
    балл = 0.0
    for глагол in ("открой", "закрой", "запусти", "включи", "выключи",
                   "найди", "покажи", "сверни", "разверни", "поставь",
                   "переключи", "таймер", "громче", "тише", "пауза"):
        if " " + глагол in низ:
            балл += 3.0
            break
    if "арсенал" in низ:
        балл += 1.0
    try:
        import indexer
        подсказать = getattr(indexer, "подсказать_приложение", None)
        if callable(подсказать):
            имя, схожесть = подсказать(текст)
            if имя and схожесть >= 60:
                балл += 3.0
    except Exception:
        pass
    балл += min(len(текст.split()), 8) * 0.15
    return балл


def _распознать_с_грамматикой(модель, аудио, грамматика):
    """
    Один проход распознавания.

    грамматика=None - обычное распознавание без ограничений (свободная речь).
    """
    from vosk import KaldiRecognizer
    import json as _json
    if грамматика:
        распознаватель = KaldiRecognizer(
            модель, SAMPLE_RATE,
            _json.dumps(список_слов(грамматика), ensure_ascii=False))
    else:
        распознаватель = KaldiRecognizer(модель, SAMPLE_RATE)
    распознаватель.AcceptWaveform(
        аудио.get_raw_data(convert_rate=SAMPLE_RATE, convert_width=2))
    return _json.loads(распознаватель.FinalResult()).get("text", "")


def список_слов(грамматика):
    return list(грамматика)


def _recognize_offline(audio):
    """
    Офлайн-распознавание через Vosk с подсказкой словаря команд.

    Делаем проход по словарю (точно) и обычный проход. Из двух вариантов
    берём тот, который больше похож на настоящую команду. Так «открой
    медиаджет» узнаётся как MediaJet, а не как «открой медальон».
    """
    global _модель_офлайн_беда
    try:
        import vosk  # noqa: F401
    except Exception:
        _модель_офлайн_беда = "не установлена библиотека vosk"
        return ""
    модель = _загрузить_модель_офлайн()
    if модель is None:
        return ""
    начало = time.monotonic()

    # Проход 1: русская модель, свободное распознавание.
    свободный = ""
    try:
        свободный = _распознать_с_грамматикой(модель, audio, None)
    except Exception as сбой:
        _модель_офлайн_беда = str(сбой)

    # Проход 2: русская модель со словарём команд (точнее, но только
    # знакомые слова).
    точный = ""
    if not _есть_глагол(свободный) or not _похоже_на_программу(свободный):
        словарь = словарь_распознавания()
        if словарь:
            try:
                точный = _распознать_с_грамматикой(модель, audio, словарь)
            except Exception as сбой:
                _модель_офлайн_беда = str(сбой)

    английский = ""
    модель_англ = _загрузить_модель_англ()
    if модель_англ is not None:
        try:
            # Английская модель со словарём названий программ: так «MediaJet»
            # узнаётся буквами, а не «мине держит».
            грамматика_англ = словарь_распознавания_англ()
            английский = _распознать_с_грамматикой(
                модель_англ, audio, грамматика_англ or None)
        except Exception as сбой:
            _модель_офлайн_беда = str(сбой)

    итог = _собрать_фразу(свободный, точный, английский)
    # Если распознавание вдруг задумалось надолго - пишем в журнал. Иначе
    # со стороны это выглядит как «перестал слышать».
    заняло = time.monotonic() - начало
    if заняло > 5.0:
        _одна_жалоба("Распознавание заняло " + str(round(заняло, 1)) +
                     " с. Если это повторяется, словарь слишком большой.")
    return итог


def _похоже_на_программу(текст):
    """Узнаётся ли в услышанном название программы с этого компьютера."""
    if not текст:
        return False
    try:
        import indexer
        подсказать = getattr(indexer, "подсказать_приложение", None)
        if not callable(подсказать):
            return False
        имя, схожесть = подсказать(текст, порог=60)
        return bool(имя) and схожесть >= 60
    except Exception:
        return False


def словарь_распознавания_англ():
    """Названия программ латиницей - для английской модели."""
    try:
        import indexer
        получить = getattr(indexer, "названия_латиницей", None)
        if callable(получить):
            слова = получить()
            if слова:
                return слова + ["open", "close", "run", "start", "launch"]
    except Exception:
        pass
    return ["open", "close", "run", "start", "launch"]


def _собрать_фразу(русский_свободный, русский_точный, английский):
    """
    Склеивает итог из трёх распознаваний.

    Смысл: команду («открой», «закрой») надёжно слышит русская модель, а
    название программы - английская. Поэтому берём глагол из русского
    варианта, а название - из того варианта, где оно узнаётся лучше.
    """
    try:
        import indexer
        подсказать = getattr(indexer, "подсказать_приложение", None)
    except Exception:
        подсказать = None

    def имя_программы(текст):
        if not текст or not callable(подсказать):
            return "", 0
        try:
            return подсказать(текст, порог=60)
        except Exception:
            return "", 0

    лучший_рус = русский_свободный or русский_точный
    for вариант in (русский_свободный, русский_точный):
        if _есть_глагол(вариант) and _похоже_на_программу(вариант):
            лучший_рус = вариант
            break
    else:
        for вариант in (русский_точный, русский_свободный):
            if _есть_глагол(вариант):
                лучший_рус = вариант
                break

    if not английский:
        return _подправить_команду(лучший_рус)

    имя_англ, схожесть_англ = имя_программы(английский)
    имя_рус, схожесть_рус = имя_программы(лучший_рус)
    if not имя_англ or схожесть_англ < 60:
        return _подправить_команду(лучший_рус)
    if имя_рус and схожесть_рус >= схожесть_англ:
        return _подправить_команду(лучший_рус)

    глагол = _первый_глагол(лучший_рус) or _первый_глагол(английский)
    if not глагол:
        # Глагола не слышно, но название узнано - считаем, что просят открыть.
        return "открой " + имя_англ
    return глагол + " " + имя_англ


def _первый_глагол(текст):
    """Находит глагол команды в услышанном (по-русски или по-английски)."""
    if not текст:
        return ""
    низ = " " + str(текст).lower() + " "
    перевод = {"открой": "открой", "открыть": "открой", "запусти": "открой",
               "включи": "открой", "закрой": "закрой", "закрыть": "закрой",
               "выключи": "закрой", "сверни": "сверни", "покажи": "покажи",
               "найди": "найди",
               "open": "открой", "launch": "открой", "run": "открой",
               "start": "открой", "close": "закрой", "quit": "закрой",
               "exit": "закрой"}
    for слово, глагол in перевод.items():
        if " " + слово in низ:
            return глагол
    return ""


def _есть_глагол(текст):
    """Прозвучала ли в услышанном команда действия."""
    if not текст:
        return False
    низ = " " + текст.lower() + " "
    return any(" " + глагол in низ for глагол in
               ("открой", "закрой", "запусти", "включи", "выключи", "найди",
                "покажи", "сверни", "разверни", "поставь", "переключи",
                "таймер", "громче", "тише", "пауза", "стоп", "молчи"))


def _подправить_команду(текст):
    """
    Мелкая правка узнанного: падежи у названий программ.

    «Открой телеграмму» и «закрой хроме» Vosk слышит верно, но программа
    называется «телеграм» и «хром». Приводим слово к имени программы с
    этого компьютера, чтобы не искать вслепую.
    """
    if not текст:
        return текст
    try:
        import indexer
        исправить = getattr(indexer, "исправить_названия", None)
        if callable(исправить):
            return исправить(текст)
    except Exception:
        pass
    return текст


# ================= СЛОВО-АКТИВАТОР =================
#
# Задача: услышать активатор, даже если модель произнесла его криво
# («арселал», «ансенал», «арсенат»), и убрать мусор перед ним
# («так так так арсенал открой руми» -> «арсенал открой руми»).

_МУСОР_ПЕРЕД_АКТИВАТОРОМ = {"так", "ну", "э", "ээ", "эм", "мм", "эй", "слушай",
                            "слушайте", "короче", "окей", "вот", "и", "а", "да",
                            "пожалуйста", "может", "ага", "угу"}


def _мусор_слово(слово):
    """Заикание или вводное слово: «так», «ну», «эээ», «ммм»."""
    if not слово:
        return True
    if слово in _МУСОР_ПЕРЕД_АКТИВАТОРОМ:
        return True
    return len(слово) <= 4 and len(set(слово)) == 1


def _скелет_активатора(слово):
    """Согласные слова: «арселал» и «арсенал» -> «арсл»/«арснл»."""
    слово = str(слово).lower().replace("ё", "е")
    гласные = "аеиоуыэюяй"
    звонкие = {"д": "т", "б": "п", "з": "с", "ж": "ш", "г": "к", "в": "ф"}
    return "".join(звонкие.get(символ, символ) for символ in слово if символ not in гласные)


def _расстояние(левое, правое):
    """Сколько букв надо изменить (расстояние Левенштейна)."""
    if левое == правое:
        return 0
    предыдущая = list(range(len(правое) + 1))
    for позиция, символ in enumerate(левое, 1):
        текущая = [позиция]
        for другая, чужой in enumerate(правое, 1):
            текущая.append(min(предыдущая[другая] + 1,
                               текущая[другая - 1] + 1,
                               предыдущая[другая - 1] + (символ != чужой)))
        предыдущая = текущая
    return предыдущая[-1]


def _похожесть_активатора(слово, вариант):
    """0..100: насколько услышанное слово похоже на вариант активатора."""
    if not слово or not вариант:
        return 0
    if слово == вариант:
        return 100
    if len(слово) < 4 or len(вариант) < 4:
        return 0
    if _скелет_активатора(слово) == _скелет_активатора(вариант):
        return 95
    if слово.startswith(вариант) or вариант.startswith(слово):
        return 90
    # слух путает одну-две буквы: «арсенат», «арселал», «ансенал»
    допустимо = 2 if len(вариант) >= 7 else 1
    ошибок = _расстояние(слово, вариант)
    if ошибок <= допустимо:
        return 88 - ошибок * 4
    try:
        import difflib
        схожесть = difflib.SequenceMatcher(None, слово, вариант).ratio()
    except Exception:
        return 0
    return int(round(схожесть * 80))


def _варианты_активатора():
    """
    (главное имя, все варианты произношения).

    Варианты берём из настроек: там и свои слова со вкладки «Слова», и
    похожие по звучанию. Главное имя - то, что записано в настройках: именно
    к нему приводим услышанное, иначе «терминал» из списка созвучий мог бы
    стать именем Арсенала.
    """
    try:
        главное = re.sub(r"[^а-яa-z0-9 ]", "",
                         str(config.get("wake_word") or "арсенал").lower().replace("ё", "е")).strip()
    except Exception:
        главное = "арсенал"
    главное = главное or "арсенал"
    варианты = [главное]
    try:
        for слово in config.wake_variants():
            вариант = re.sub(r"[^а-яa-z0-9 ]", "", str(слово).lower().replace("ё", "е")).strip()
            if вариант and вариант not in варианты:
                варианты.append(вариант)
    except Exception:
        pass
    return главное, варианты


def исправить_активатор(текст):
    """
    Приводит активатор к одному написанию и убирает мусор перед ним.

    «так так так арселал открой руми» -> «арсенал открой руми».
    Если активатора нет, текст возвращается как есть: команды без обращения
    обрабатываются как раньше.
    """
    if not текст:
        return текст
    главный, варианты = _варианты_активатора()
    исходные = str(текст).split()
    слова = [re.sub(r"[^а-яa-z0-9]", "", слово.lower().replace("ё", "е")) for слово in исходные]
    лучший = None
    for позиция, слово in enumerate(слова[:8]):
        for вариант in варианты:
            балл = _похожесть_активатора(слово, вариант)
            if балл >= 78 and (лучший is None or балл > лучший[1]):
                лучший = (позиция, балл, False)
        # активатор, разорванный на два слова: «арсе нал».
        # Склейка должна быть ПО ДЛИНЕ как вариант, иначе «арсенал открой»
        # склеивалось в «арсеналоткрой» и слово «открой» терялось.
        if позиция + 1 < len(слова) and len(слово) <= 8:
            склейка = слово + слова[позиция + 1]
            for вариант in варианты:
                if len(склейка) <= len(вариант) + 2 and \
                        _похожесть_активатора(склейка, вариант) >= 90:
                    if лучший is None or 96 > лучший[1]:
                        лучший = (позиция, 96, True)
                        break
    if лучший is None:
        return текст
    позиция, _балл, склейка = лучший
    перед = [слово for слово in слова[:позиция] if слово]
    if перед and not all(_мусор_слово(слово) for слово in перед):
        # Перед активатором сказано что-то осмысленное («открой арсенал») -
        # не трогаем фразу, иначе из названия программы сделаем обращение.
        return текст
    остаток = исходные[позиция + 2:] if склейка else исходные[позиция + 1:]
    было_в_хвосте = len(остаток)
    # «арсенал арсенал открой стим» - второй активатор лишний
    while остаток:
        первое = re.sub(r"[^а-яa-z0-9]", "", остаток[0].lower().replace("ё", "е"))
        if any(_похожесть_активатора(первое, вариант) >= 82 for вариант in варианты):
            остаток = остаток[1:]
            continue
        break
    if (not склейка and not перед and слова[позиция] == главный
            and len(остаток) == было_в_хвосте):
        # Активатор уже в правильной форме и стоит первым: фразу не трогаем,
        # чтобы сохранить заглавные буквы и запятые («Арсенал, привет»).
        return текст
    хвост = " ".join(остаток).strip(" ,.!?")
    return (главный + " " + хвост).strip()


# ==================== ПРАВКА УСЛЫШАННОГО ====================
#
# Распознаватель ошибается предсказуемо: «блок нот» вместо «блокнот»,
# «аткрой» вместо «открой», «диспечер» вместо «диспетчер». Такие ошибки
# видно заранее, поэтому исправляем их до разбора команды: команда
# срабатывает с первого раза, и человеку не приходится повторять.
#
# Глаголы правим всегда - это всегда команда. Названия программ правим
# только в команде (есть глагол «открой», «закрой» и подобные), чтобы не
# портить вопросы вроде «что такое блок нот».

_ПРАВКА_ГЛАГОЛОВ = (
    (r"\bаткрой(те)?\b", "открой"),
    (r"\bоткрои(те)?\b", "открой"),
    (r"\bоткройти\b", "открой"),
    (r"\bзакрои(те)?\b", "закрой"),
    (r"\bзакройти\b", "закрой"),
    (r"\bзапустити\b", "запусти"),
    (r"\bвключяй\b", "включай"),
    (r"\bвыключяй\b", "выключай"),
    (r"\bпакажи\b", "покажи"),
    (r"\bнайдити\b", "найди"),
)

_ПРАВКА_ПРОГРАММ = (
    (r"\bблок[\s\-]*нот", "блокнот"),
    (r"\bблакнот", "блокнот"),
    (r"\bблокнат", "блокнот"),
    (r"\bблокно\b", "блокнот"),
    (r"\bкалькулятар", "калькулятор"),
    (r"\bкарзин", "корзин"),
    (r"\bпровадник", "проводник"),
    (r"\bдиспечер", "диспетчер"),
    (r"\bдиспетчер\s+задачь", "диспетчер задач"),
    (r"\bдиспетчер\s+задачя", "диспетчер задач"),
    (r"\bпэйнт\b", "paint"),
    (r"\bпэнт\b", "paint"),
    (r"\bпанель\s+управление\b", "панель управления"),
)

# Слова, после которых фраза - точно команда, а не вопрос.
_ГЛАГОЛЫ_КОМАНД = ("открой", "открыть", "закрой", "закрыть", "запусти",
                   "включи", "выключи", "сверни", "разверни", "покажи",
                   "найди", "перейди", "переключи", "верни", "убери")


def исправить_услышанное(текст):
    """Правит предсказуемые ошибки распознавания до разбора команды."""
    if not текст:
        return текст
    результат = текст
    for образец, замена in _ПРАВКА_ГЛАГОЛОВ:
        try:
            результат = re.sub(образец, замена, результат, flags=re.IGNORECASE)
        except Exception:
            continue
    низ = результат.lower()
    if any(глагол in низ for глагол in _ГЛАГОЛЫ_КОМАНД):
        for образец, замена in _ПРАВКА_ПРОГРАММ:
            try:
                результат = re.sub(образец, замена, результат, flags=re.IGNORECASE)
            except Exception:
                continue
    результат = re.sub(r"\s+", " ", результат).strip()
    if результат != текст:
        print("[Слух] Услышал «{}», понял «{}».".format(текст, результат))
    return результат


def _с_активатором(текст):
    """Правка активатора перед отдачей текста в main."""
    if not текст:
        return текст
    try:
        return исправить_активатор(текст)
    except Exception:
        return текст


def _recognize_bilingual(recognizer, audio):
    """
    Слушает фразу тем распознавателем, который выбрал человек.

    Никакого самопереключения: выбран Google - работаем только через
    Google, выбрал офлайн - только офлайн. Если выбранный движок не смог,
    честно пишем причину в журнал (и подсказываем переключить в настройках),
    но сами режим не меняем.
    """
    global _движок_сейчас
    режим = режим_распознавания()

    if режим == "offline":
        _движок_сейчас = "offline"
        текст = _с_активатором(_recognize_offline(audio))
        if not текст:
            готов, причина = офлайн_готов()
            _одна_жалоба("Офлайн-распознаватель молчит: " +
                         (причина if not готов else
                          _модель_офлайн_беда or "фраза не разобрана"))
        return текст

    _движок_сейчас = "google"
    if not _интернет_есть():
        # Не подменяем движок сами: человек выбрал Google.
        _одна_жалоба("Интернета нет, а выбран распознаватель Google. "
                     "Скажите в настройках «Распознавание речи» -> "
                     "«Офлайн (без интернета)», чтобы слышать без сети.")
        return ""
    try:
        return _с_активатором(_recognize_google_phrase(recognizer, audio))
    except Exception as exc:
        _одна_жалоба("Не удалось распознать речь через Google: " + str(exc))
        return ""
