# -*- coding: utf-8 -*-
"""
ОФЛАЙН-РАСПОЗНАВАТЕЛЬ: разовая подготовка.

Что делает:
  1) ставит библиотеку vosk (распознаёт речь прямо на компьютере);
  2) скачивает модель русского языка (около 45 МБ) в папку model рядом
     с программой;
  3) проверяет, что всё работает, и пишет «ГОТОВО».

Запускать один раз. Интернет нужен только на это скачивание.

Если скачать автоматически не получается (антивирус, прокси, фильтр),
можно вручную: скачайте
    https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip
и положите этот ZIP рядом с Арсеналом. Скрипт сам распакует его в model.
"""
import os
import ssl
import sys
import glob
import shutil
import subprocess
import tempfile
import zipfile
import urllib.request

ЗДЕСЬ = os.path.dirname(os.path.abspath(__file__))

# Две модели, и обе нужны:
#   русская  - понимает команды («открой», «закрой», «таймер»);
#   английская - узнаёт названия программ (MediaJet, Steam, Teams), потому
#   что русская модель физически не может написать их латиницей.
МОДЕЛИ = (
    {
        "имя": "vosk-model-small-ru-0.22",
        "папка": "model",
        "адрес": "https://alphacephei.com/vosk/models/"
                 "vosk-model-small-ru-0.22.zip",
        "что": "русская (команды)",
    },
    {
        "имя": "vosk-model-small-en-us-0.15",
        "папка": "model-en",
        "адрес": "https://alphacephei.com/vosk/models/"
                 "vosk-model-small-en-us-0.15.zip",
        "что": "английская (названия программ)",
    },
)
МОДЕЛЬ_ИМЯ = МОДЕЛИ[0]["имя"]
ПАПКА_МОДЕЛИ = os.path.join(ЗДЕСЬ, МОДЕЛИ[0]["папка"])
АДРЕСА_МОДЕЛИ = (МОДЕЛИ[0]["адрес"], МОДЕЛИ[0]["адрес"].replace("https://", "http://"))
ИМЕНА_МОДЕЛИ = ("model", "vosk-model-ru", МОДЕЛЬ_ИМЯ, "vosk-model-small-ru")


def шаг(текст):
    print("==> " + текст, flush=True)


def беда(текст):
    print("ОШИБКА: " + текст, flush=True)


def есть_vosk():
    try:
        import vosk  # noqa: F401
        return True
    except Exception:
        return False


def поставить_vosk():
    if есть_vosk():
        шаг("Библиотека vosk уже стоит.")
        return True
    шаг("Ставлю библиотеку vosk (это разово, около 10 МБ)...")
    попытки = [
        ("обычная установка", [sys.executable, "-m", "pip", "install",
                               "--upgrade", "vosk"]),
        ("для текущего пользователя", [sys.executable, "-m", "pip", "install",
                                       "--upgrade", "--user", "vosk"]),
        ("через основной каталог PyPI", [sys.executable, "-m", "pip",
                                         "install", "--upgrade", "vosk",
                                         "--index-url",
                                         "https://pypi.org/simple"]),
    ]
    for название, команда in попытки:
        try:
            ход = subprocess.run(команда, capture_output=True, text=True)
        except Exception as сбой:
            print("    " + название + ": " + str(сбой), flush=True)
            continue
        if есть_vosk():
            шаг("Библиотека vosk установлена (" + название + ").")
            return True
        хвост = (ход.stderr or ход.stdout or "").strip().splitlines()
        if хвост:
            print("    " + хвост[-1][:200], flush=True)
    беда("Не получилось поставить vosk. Выполните вручную в этой папке:"
         "\n    pip install vosk\nи запустите этот файл снова.")
    return False


def модель_уже_есть():
    for имя in ИМЕНА_МОДЕЛИ:
        путь = os.path.join(ЗДЕСЬ, имя)
        if os.path.isdir(путь) and os.listdir(путь):
            return путь
    return None


def _открыть_архив():
    """Открывает соединение. Если антивирус ломает проверку подписи -
    пробуем без неё (файл всё равно проверяется при распаковке)."""
    контексты = [None]
    try:
        контексты.append(ssl._create_unverified_context())
    except Exception:
        pass
    последняя = None
    for контекст in контексты:
        try:
            if контекст is None:
                return urllib.request.urlopen(АДРЕСА_МОДЕЛИ[0], timeout=30)
            return urllib.request.urlopen(АДРЕСА_МОДЕЛИ[0], timeout=30,
                                          context=контекст)
        except Exception as сбой:
            последняя = сбой
    raise последняя if последняя else RuntimeError("нет соединения")


def скачать_модель(описание=None):
    """Скачивает и распаковывает одну модель (по умолчанию - русскую)."""
    if описание is not None:
        return _скачать_одну(описание)
    найдено = модель_уже_есть()
    if найдено:
        шаг("Модель русского языка уже на месте: " + найдено)
        return True

    # Рядом мог лежать скачанный вручную архив - им и пользуемся.
    for архив_путь in sorted(glob.glob(os.path.join(ЗДЕСЬ, "*vosk*model*.zip"))):
        шаг("Нашёл скачанный архив: " + os.path.basename(архив_путь))
        return распаковать(архив_путь)

    шаг("Скачиваю модель русского языка (около 45 МБ). "
        "Не закрывайте окно, это разово...")
    временный = os.path.join(tempfile.gettempdir(), МОДЕЛЬ_ИМЯ + ".zip")

    for номер in (1, 2, 3):
        адрес = АДРЕСА_МОДЕЛИ[0] if номер < 3 else АДРЕСА_МОДЕЛИ[1]
        try:
            запрос = urllib.request.Request(адрес, headers={
                "User-Agent": "Arsenal-offline-setup"})
            контекст = None
            try:
                контекст = ssl._create_unverified_context()
            except Exception:
                pass
            with urllib.request.urlopen(запрос, timeout=60,
                                        context=контекст) as ответ, \
                    open(временный, "wb") as файл:
                всего = int(ответ.headers.get("Content-Length") or 0)
                скачано = 0
                while True:
                    кусок = ответ.read(262144)
                    if not кусок:
                        break
                    файл.write(кусок)
                    скачано += len(кусок)
                    if всего:
                        процент = min(100, скачано * 100 // всего)
                        print("\r    скачано: {}%".format(процент),
                              end="", flush=True)
            print("", flush=True)
            if os.path.getsize(временный) < 5_000_000:
                raise RuntimeError("файл слишком маленький, скачивание прервалось")
            шаг("Модель скачана.")
            return распаковать(временный)
        except Exception as сбой:
            print("", flush=True)
            print("    попытка {} не удалась: {}".format(номер, сбой), flush=True)
            if номер < 3:
                print("    пробую ещё раз...", flush=True)

    беда("Скачать модель не удалось. Сделайте так (это просто):\n"
         "  1) откройте в браузере\n"
         "     https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip\n"
         "  2) скачайте файл и положите его в папку с Арсеналом\n"
         "  3) запустите этот файл снова - он распакует архив сам.\n"
         "Интернет для этого нужен только сейчас.")
    return False


def _скачать_одну(описание):
    """Скачивание одной модели из списка МОДЕЛИ."""
    имя_модели = описание["имя"]
    папка = os.path.join(ЗДЕСЬ, описание["папка"])
    if os.path.isdir(папка) and os.listdir(папка):
        шаг("Модель уже на месте: " + описание["что"])
        return True
    for готовый in (имя_модели, описание["папка"]):
        путь = os.path.join(ЗДЕСЬ, готовый)
        if os.path.isdir(путь) and os.listdir(путь):
            шаг("Модель уже на месте: " + описание["что"])
            return True
    for архив_путь in sorted(glob.glob(os.path.join(ЗДЕСЬ, "*" + имя_модели + "*.zip"))):
        шаг("Нашёл скачанный архив: " + os.path.basename(архив_путь))
        return распаковать(архив_путь, описание)
    for номер in (1, 2):
        try:
            запрос = urllib.request.Request(
                описание["адрес"], headers={"User-Agent": "Arsenal-offline-setup"})
            контекст = None
            try:
                контекст = ssl._create_unverified_context()
            except Exception:
                pass
            временный = os.path.join(tempfile.gettempdir(), имя_модели + ".zip")
            with urllib.request.urlopen(запрос, timeout=60, context=контекст) as ответ, \
                    open(временный, "wb") as файл:
                всего = int(ответ.headers.get("Content-Length") or 0)
                скачано = 0
                while True:
                    кусок = ответ.read(262144)
                    if not кусок:
                        break
                    файл.write(кусок)
                    скачано += len(кусок)
                    if всего:
                        print("\r    скачано: {}%".format(
                            min(100, скачано * 100 // всего)), end="", flush=True)
            print("", flush=True)
            if os.path.getsize(временный) < 3_000_000:
                raise RuntimeError("файл слишком маленький")
            return распаковать(временный, описание)
        except Exception as сбой:
            print("    попытка {} не удалась: {}".format(номер, сбой), flush=True)
    беда("Не удалось скачать модель " + описание["что"] + ". Скачайте вручную:\n    "
         + описание["адрес"] + "\nи положите ZIP рядом с Арсеналом.")
    return False


def распаковать(архив_путь, описание=None):
    шаг("Распаковываю модель...")
    try:
        with zipfile.ZipFile(архив_путь) as архив:
            архив.extractall(ЗДЕСЬ)
    except Exception as сбой:
        беда("Не удалось распаковать модель: " + str(сбой))
        return False
    finally:
        if архив_путь.startswith(tempfile.gettempdir()):
            try:
                os.remove(архив_путь)
            except Exception:
                pass

    if описание is not None:
        распакованная = os.path.join(ЗДЕСЬ, описание["имя"])
        цель = os.path.join(ЗДЕСЬ, описание["папка"])
        if os.path.isdir(распакованная) and not os.path.isdir(цель):
            try:
                os.replace(распакованная, цель)
            except Exception:
                try:
                    shutil.move(распакованная, цель)
                except Exception:
                    pass
        шаг("Модель на месте: " + цель)
        return True
    распакованная = os.path.join(ЗДЕСЬ, МОДЕЛЬ_ИМЯ)
    if os.path.isdir(распакованная) and not os.path.isdir(ПАПКА_МОДЕЛИ):
        try:
            os.replace(распакованная, ПАПКА_МОДЕЛИ)
        except Exception:
            try:
                shutil.move(распакованная, ПАПКА_МОДЕЛИ)
            except Exception:
                pass
    найдено = модель_уже_есть()
    if найдено:
        шаг("Модель на месте: " + найдено)
        return True
    беда("Архив распаковался, но папку с моделью найти не удалось. "
         "Проверьте папку с Арсеналом.")
    return False


def проверить():
    шаг("Проверяю офлайн-распознавание...")
    try:
        import json
        from vosk import Model, KaldiRecognizer, SetLogLevel
        try:
            SetLogLevel(-1)     # без этого Vosk печатает служебные LOG-строки
        except Exception:
            pass
    except Exception as сбой:
        беда("Библиотека vosk не загружается: " + str(сбой))
        return False
    for описание in МОДЕЛИ:
        папка = os.path.join(ЗДЕСЬ, описание["папка"])
        if not os.path.isdir(папка):
            беда("Нет модели: " + описание["что"] + " (" + папка + ")")
            return False
        try:
            модель = Model(папка)
            распознаватель = KaldiRecognizer(модель, 16000)
            распознаватель.AcceptWaveform(b"\x00" * 3200)
            json.loads(распознаватель.FinalResult())
        except Exception as сбой:
            беда("Модель не открылась (" + описание["что"] + "): " + str(сбой))
            return False
        шаг("Модель проверена: " + описание["что"])
    return True


def main():
    print("ПОДГОТОВКА ОФЛАЙН-РАСПОЗНАВАТЕЛЯ РЕЧИ", flush=True)
    print("Интернет нужен только сейчас, для скачивания. "
          "Потом он не понадобится.", flush=True)
    print("Папка программы: " + ЗДЕСЬ, flush=True)
    print("", flush=True)
    if not поставить_vosk():
        return 1
    for описание in МОДЕЛИ:
        шаг("Модель: " + описание["что"])
        if not _скачать_одну(описание):
            return 1
    if not проверить():
        return 1
    print("", flush=True)
    print("ГОТОВО: офлайн-распознаватель установлен.", flush=True)
    print("В настройках Арсенала: «Распознавание речи» -> "
          "«Офлайн (без интернета)».", flush=True)
    print("Без интернета Арсенал слышит и открывает программы, файлы и "
          "папки на компьютере.", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nОтменено.", flush=True)
        sys.exit(1)
    except Exception as сбой:
        print("ОШИБКА: " + str(сбой), flush=True)
        sys.exit(1)
