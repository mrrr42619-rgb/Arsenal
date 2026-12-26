# -*- coding: utf-8 -*-
"""Локальная Qwen для Арсенала. Модель и CPU-движок ставятся по кнопке.
Сборка 2026-08-23. Никакого сетевого сервера или ключей для работы нет.
"""
import errno
import json
import hashlib
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

ВЕРСИЯ = '2026-08-25-local-qwen3-scan-40'
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'arsenal_local_model')
ENGINE = os.path.join(DATA, 'engine', 'llama-cli.exe' if os.name == 'nt' else 'llama-cli')
# Для 16 ГБ ОЗУ: Qwen3-8B Q4_K_M (около 5,0 ГБ). Для 32 ГБ: Qwen3-14B Q4_K_M (около 9,0 ГБ).
# SHA-256 и размеры закреплены по LFS-объектам; загрузка проверяется целиком.
_MODEL_PROFILES = {
    '16gb': {
        'name': 'Qwen3-8B Q4_K_M',
        'filename': 'Qwen3-8B-Q4_K_M.gguf',
        'size': 5027783488,
        'sha': 'd98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785',
        'repo': 'Qwen/Qwen3-8B-GGUF',
        'revision': '6a569868d07d3bd59e8b97fb001bf8c0b254bb20',
        'download': 'около 5,0 ГБ',
        'minimum_ram': 16,
    },
    '32gb': {
        'name': 'Qwen3-14B Q4_K_M',
        'filename': 'Qwen3-14B-Q4_K_M.gguf',
        'size': 9001752960,
        'sha': '500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0',
        'repo': 'Qwen/Qwen3-14B-GGUF',
        'revision': 'c75e7b2d0234068f674a1bacf548ea32e27ccd29',
        'download': 'около 9,0 ГБ',
        'minimum_ram': 32,
    },
}
MODEL_TIER = '16gb'
MODEL_NAME = ''
MODEL = ''
MODEL_SIZE = 0
MODEL_SHA = ''
MODEL_SOURCES = ()
MODEL_DOWNLOAD_LABEL = ''
# Совместимость с уже установленным прежним Qwen 1.5B: он останется резервом,
# пока пользователь не скачает выбранную новую модель.
LEGACY_MODEL = os.path.join(DATA, 'qwen2.5-1.5b-instruct-q4_k_m.gguf')
LEGACY_MODEL_SIZE = 1117320736


def selected_model_available():
    return движок_есть() and os.path.isfile(MODEL) and os.path.getsize(MODEL) == MODEL_SIZE


def model_status():
    if selected_model_available():
        return MODEL_NAME
    if движок_есть() and os.path.isfile(LEGACY_MODEL) and os.path.getsize(LEGACY_MODEL) == LEGACY_MODEL_SIZE:
        return 'Qwen2.5-1.5B (старый резерв; лучше установить выбранную Qwen3)'
    return 'модель не установлена'


def _забыть_движок():
    """Сбрасывает записку о том, с какой сборкой движка работали."""
    try:
        os.remove(os.path.join(DATA, 'engine', 'gpu.txt'))
    except OSError:
        pass


def объём_озу():
    """Сколько оперативной памяти в компьютере, в гигабайтах (0 - неизвестно)."""
    try:
        if os.name == 'nt':
            import ctypes
            class _Сведения(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong),
                            ('dwMemoryLoad', ctypes.c_ulong),
                            ('ullTotalPhys', ctypes.c_ulonglong),
                            ('ullAvailPhys', ctypes.c_ulonglong),
                            ('ullTotalPageFile', ctypes.c_ulonglong),
                            ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong),
                            ('ullAvailVirtual', ctypes.c_ulonglong),
                            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
            сведения = _Сведения()
            сведения.dwLength = ctypes.sizeof(_Сведения)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(сведения)):
                return int(round(сведения.ullTotalPhys / (1024 ** 3)))
        return 0
    except Exception:
        return 0


def подходящий_профиль(озу_гб=0):
    """
    Какой набор весов выбрать под этот компьютер.

    Это не «лучше/хуже», а «влезет/не влезет»: загруженная модель целиком
    живёт в оперативной памяти. 8B (около 5 ГБ) спокойно работает при 16 ГБ,
    а 14B (около 9 ГБ) при 16 ГБ упирается в память и начинает читать веса
    с диска - то есть отвечает медленнее, чем 8B.
    """
    озу_гб = озу_гб or объём_озу()
    нужно_8 = _MODEL_PROFILES['16gb']['minimum_ram']
    нужно_14 = _MODEL_PROFILES['32gb']['minimum_ram']
    if not озу_гб:
        return '16gb', 'объём ОЗУ определить не удалось, беру 8B'
    if озу_гб >= нужно_14:
        return '32gb', f'{озу_гб} ГБ ОЗУ - хватает на 14B'
    if озу_гб >= нужно_8:
        return '16gb', f'{озу_гб} ГБ ОЗУ - под 14B мало, надёжнее 8B'
    return '16gb', (f'{озу_гб} ГБ ОЗУ - маловато даже для 8B: '
                    'закройте лишние программы')


def set_model_tier(tier):
    """Переключает активную GGUF-модель; не удаляет уже скачанные профили."""
    global MODEL_TIER, MODEL_NAME, MODEL, MODEL_SIZE, MODEL_SHA
    global MODEL_SOURCES, MODEL_DOWNLOAD_LABEL
    tier = tier if tier in _MODEL_PROFILES else '16gb'
    profile = _MODEL_PROFILES[tier]
    MODEL_TIER = tier
    MODEL_NAME = profile['name']
    MODEL = os.path.join(DATA, profile['filename'])
    MODEL_SIZE = profile['size']
    MODEL_SHA = profile['sha']
    revision = profile['revision']
    filename = profile['filename']
    repo = profile['repo']
    MODEL_SOURCES = (
        ('Hugging Face', f'https://huggingface.co/{repo}/resolve/{revision}/{filename}?download=true'),
        ('HF Mirror', f'https://hf-mirror.com/{repo}/resolve/{revision}/{filename}?download=true'),
    )
    MODEL_DOWNLOAD_LABEL = profile['download']
    # Профиль сменился - значит и файл модели другой. Записка о проверенной
    # сборке (gpu.txt) относилась к прежнему файлу: сбрасываем, чтобы движок
    # один раз проверил новый, а не гадал по старой записке.
    _забыть_движок()
    return dict(profile)


try:
    import config as _config
    set_model_tier(_config.get('local_model_tier', '16gb'))
    _config.on_change(lambda key, value: set_model_tier(value)
                      if key == 'local_model_tier' else None)
except Exception:
    set_model_tier('16gb')

ENGINE_BASE = 'https://github.com/ggml-org/llama.cpp/releases/download/b6000/'

# Сборки движка. Раньше бралась только процессорная - поэтому видеокарта
# вообще не использовалась, и модель считала на CPU (медленно).
#   vulkan - основной вариант: работает и на NVIDIA, и на AMD, и на
#            встроенной графике, весит 22 МБ, свежий драйвер не нужен;
#   cpu    - запасной, если видеокарты нет вовсе.
# Сборку CUDA (135 МБ + 390 МБ библиотек) из набора убрали: она быстрее на
# бумаге, но при старом драйвере молча считает на процессоре, а выигрыш от
# неё виден только на моделях крупнее 8B. Одна универсальная сборка надёжнее
# двух на выбор.
ENGINE_BUILDS = {
    'x64': ('llama-b6000-bin-win-cpu-x64.zip',
            'b32ae2698268562f951c983cac8333607b9d5b546de17fd800a02fbc58b06b6d'),
    'arm64': ('llama-b6000-bin-win-cpu-arm64.zip',
              '19256ede1c903586845dc64e3918feb60999416bfa81bfe05a8adff0f268b27f'),
}
# Размеры и контрольные суммы взяты из описания выпуска llama.cpp b6000.
GPU_BUILDS = {
    'vulkan': {
        'zip': 'llama-b6000-bin-win-vulkan-x64.zip',
        'sha': 'ec23abe97f35c2c2a6f59bf1c2202b447809412edbe0369b75958a786f113def',
        'size': 22983105,
        'runtime': None,
        'label': 'видеокарта (Vulkan)',
    },
    'cpu': {
        'zip': 'llama-b6000-bin-win-cpu-x64.zip',
        'sha': 'b32ae2698268562f951c983cac8333607b9d5b546de17fd800a02fbc58b06b6d',
        'size': 14374025,
        'runtime': None,
        'label': 'процессор (медленный вариант)',
    },
}
# Файл движка ищем без учёта .exe: PowerShell и Python иногда видят одно и
# то же имя по-разному, а из-за этого проверка ошибочно писала «движок не
# установлен», хотя llama-cli.exe лежал в папке.
_CLI_ИМЯ = 'llama-cli'
_SERVER_ИМЯ = 'llama-server'


def _файл_движка(имя):
    """Полный путь к файлу движка в папке engine (или пустая строка)."""
    папка = os.path.join(DATA, 'engine')
    if not os.path.isdir(папка):
        return ''
    for файл in sorted(os.listdir(папка)):
        основа = файл[:-4].lower() if файл.lower().endswith('.exe') else файл.lower()
        if основа == имя and os.path.isfile(os.path.join(папка, файл)):
            return os.path.join(папка, файл)
    return ''


def движок_есть():
    """Установлен ли обычный движок llama-cli."""
    return bool(_файл_движка(_CLI_ИМЯ))


def сведения_о_сборке():
    """
    С какой сборкой движка работаем: 'cuda', 'vulkan', 'cpu' или ''.

    Порядок: сначала записка gpu.txt от установщика, а если её нет (или она
    пустая) - смотрим по файлам: рядом с llama-cli ищется cudart/cuda,
    иначе ggml-vulkan, иначе считаем сборку процессорной. Так проверка не
    пишет «не определена» из-за одной пропавшей записки.
    """
    папка = os.path.dirname(_файл_движка(_CLI_ИМЯ) or ENGINE)
    маркер = os.path.join(папка, 'gpu.txt')
    if os.path.isfile(маркер):
        try:
            with open(маркер, encoding='utf-8') as f:
                записано = f.read().strip().lower()
        except Exception:
            записано = ''
        if записано in ('cuda', 'vulkan', 'cpu'):
            return записано
    if not os.path.isdir(папка):
        return ''
    try:
        файлы = ' '.join(имя.lower() for имя in os.listdir(папка))
    except Exception:
        return ''
    if not файлы.strip():
        return ''
    if 'cudart' in файлы or 'cuda' in файлы or 'cublas' in файлы:
        return 'cuda'
    if 'vulkan' in файлы:
        return 'vulkan'
    if 'llama' in файлы or 'ggml' in файлы:
        return 'cpu'
    return ''


def _сведения_о_видеокартах():
    """
    Что за видеокарты в компьютере: [(название, объём памяти в МиБ)].

    Спрашиваем у Windows через PowerShell - это работает без установки
    драйверов и библиотек. Если не вышло, возвращаем пустой список и
    считаем, что видеокарты для расчётов нет.
    """
    if os.name != 'nt':
        return []
    try:
        готово = subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command',
             "Get-CimInstance Win32_VideoController | "
             "ForEach-Object { $_.Name + '|' + $_.AdapterRAM }"],
            capture_output=True, text=True, timeout=25,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        результат = []
        for строка in (готово.stdout or '').splitlines():
            if '|' not in строка:
                continue
            имя, _, память = строка.partition('|')
            имя = имя.strip()
            try:
                мб = int(память.strip() or 0) // (1024 * 1024)
            except Exception:
                мб = 0
            if имя:
                результат.append((имя, мб))
        return результат
    except Exception:
        return []


# Сборка CUDA 12.4 требует драйвер NVIDIA не старше 551.61. Если драйвер
# старше, движок молча падает на процессор - именно так получается «сборка
# cuda, а ответы медленные».
_МИНИМАЛЬНЫЙ_ДРАЙВЕР_CUDA = (551, 61)


def _версия_драйвера():
    """
    Версия видеодрайвера: [(название, версия)] - по данным Windows.

    Без этого нельзя понять, годится ли сборка CUDA: старый драйвер молча
    заставляет движок считать на процессоре.
    """
    if os.name != 'nt':
        return []
    try:
        готово = subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command',
             "Get-CimInstance Win32_VideoController | "
             "ForEach-Object { $_.Name + '|' + $_.DriverVersion }"],
            capture_output=True, text=True, timeout=25,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        итог = []
        for строка in (готово.stdout or '').splitlines():
            if '|' not in строка:
                continue
            имя, _, версия = строка.partition('|')
            if имя.strip():
                итог.append((имя.strip(), версия.strip()))
        return итог
    except Exception:
        return []


def _номер_версии(текст):
    """
    Версия драйвера в обычном виде: '551.86' -> (551, 86).

    Windows отдаёт версию NVIDIA в своём формате из четырёх чисел, например
    '32.0.16.1714' - это на самом деле 617.14, а не «32.0». Без пересчёта
    свежий драйвер выглядел старым, и Арсенал зря советовал Vulkan.
    """
    цифры = re.findall(r'\d+', str(текст or ''))
    if len(цифры) >= 4:
        # последние две группы склеиваем и берём пять последних цифр:
        # 16.1714 -> 161714 -> 617.14;  15.6094 -> 156094 -> 560.94
        склейка = цифры[2] + цифры[3]
        пять = склейка[-5:]
        if len(пять) >= 4:
            return (int(пять[:-2]), int(пять[-2:]))
    if len(цифры) >= 2:
        return (int(цифры[0]), int(цифры[1]))
    return ()


def драйвер_для_cuda():
    """
    Годится ли драйвер для сборки CUDA.

    Возвращает словарь: {'известно': True/False, 'годится': True/False,
    'версия': '551.86', 'подпись': '...'}.
    """
    сведения = _версия_драйвера()
    for имя, версия in сведения:
        if 'nvidia' not in имя.lower():
            continue
        номер = _номер_версии(версия)
        if not номер:
            return {'известно': False, 'годится': True, 'версия': версия,
                    'подпись': f'версию драйвера прочитать не удалось ({версия})'}
        годится = номер >= _МИНИМАЛЬНЫЙ_ДРАЙВЕР_CUDA
        нужно = '.'.join(str(x) for x in _МИНИМАЛЬНЫЙ_ДРАЙВЕР_CUDA)
        обычная = f'{номер[0]}.{номер[1]:02d}'
        как_есть = (f'{версия} (это {обычная})'
                    if версия.replace('.', '') != обычная.replace('.', '')[:len(версия.replace('.', ''))]
                    else версия)
        if годится:
            подпись = f'{как_есть} - для сборки CUDA годится'
        else:
            подпись = (f'{как_есть} - для сборки CUDA старый (нужен {нужно} '
                       f'или новее)')
        return {'известно': True, 'годится': годится, 'версия': версия,
                'подпись': подпись}
    return {'известно': False, 'годится': True, 'версия': '',
            'подпись': 'видеокарта NVIDIA не найдена'}


def выбор_движка():
    """
    Какую сборку движка ставить на этом компьютере.

    Возвращает "vulkan" или "cpu".

    Видеокарта есть - ставим Vulkan. Это одна сборка на все случаи: она
    работает и на NVIDIA, и на AMD, и на встроенной графике, весит 22 МБ и
    не требует свежего драйвера NVIDIA. Сборка CUDA быстрее по бумаге, но
    качает 525 МБ и при старом драйвере молча считает на процессоре - то
    есть ровно то, что у нас и было (0 слоёв из 37 на видеокарте).
    Держать две сборки на выбор незачем: выигрыш от CUDA виден только
    на моделях крупнее 8B.
    """
    if _сведения_о_видеокартах():
        return 'vulkan'
    return 'cpu'


def _установить_в_фоне(progress=print):
    """
    Ставит движок, если его нет, в отдельном потоке.

    Нужно, чтобы при запуске Арсенала ничего не скачивалось молча: установка
    начинается в фоне, а её шаги видны в журнале.
    """
    поток = threading.Thread(target=lambda: install(progress),
                             name='engine-auto-install', daemon=True)
    поток.start()
    return поток


def нужна_установка():
    """
    Есть ли чем считать модель прямо сейчас.

    Движка нет - локальная Qwen работать не может. Тогда его нужно поставить
    один раз, без вопросов и без выбора: подходящую сборку выбирает
    выбор_движка().
    """
    try:
        return not (движок_есть() and сервер_есть())
    except Exception:
        return True


def подходит_для_видеокарты(путь_движка=None):
    """Сборка движка с поддержкой видеокарты (или сведения о ней)."""
    if путь_движка:
        папка = os.path.dirname(путь_движка)
        маркер = os.path.join(папка, 'gpu.txt')
        if not os.path.isfile(маркер):
            return ''
        try:
            with open(маркер, encoding='utf-8') as f:
                return f.read().strip()
        except Exception:
            return ''
    return сведения_о_сборке()


_inference_lock = threading.Lock()
_install_lock = threading.Lock()


def available():
    """Истинно, если есть выбранная модель или прежняя совместимая резервная."""
    try:
        return (selected_model_available() or
                (движок_есть() and os.path.isfile(LEGACY_MODEL)
                 and os.path.getsize(LEGACY_MODEL) == LEGACY_MODEL_SIZE))
    except OSError:
        return False


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _download(url, target, expected_hash, progress, title, expected_size=None):
    if os.path.isfile(target):
        progress('Проверяю ранее скачанный файл: ' + title)
        if (expected_size is None or os.path.getsize(target) == expected_size) and _sha(target) == expected_hash:
            return
    partial = target + '.part'
    size = os.path.getsize(partial) if os.path.isfile(partial) else 0
    if expected_size and size > expected_size:
        os.remove(partial)
        size = 0
    if expected_size and size == expected_size:
        progress('Проверяю контрольную сумму: ' + title)
        if _sha(partial) == expected_hash:
            os.replace(partial, target)
            return
        os.remove(partial)
        size = 0
    headers = {'User-Agent': 'Arsenal-local-AI/1.0'}
    if size:
        headers['Range'] = f'bytes={size}-'
    req = urllib.request.Request(url, headers=headers)
    # Используем только прямое HTTPS-соединение, без прокси.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=90) as response:
        if response.status == 206:
            if not response.headers.get('Content-Range', '').startswith(f'bytes {size}-'):
                raise RuntimeError('Сервер вернул неверный диапазон для докачки. Повторите установку.')
            mode = 'ab'
        elif response.status == 200:
            mode = 'wb'
            size = 0
        else:
            raise RuntimeError(f'Сервер вернул HTTP {response.status}')
        total = expected_size or (size + int(response.headers.get('Content-Length') or 0))
        progress('Скачиваю ' + title + (' с докачкой' if size else '') + '...')
        last = 0.0
        with open(partial, mode) as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                size += len(chunk)
                if time.monotonic() - last >= 5:
                    pct = f' {min(100, size * 100 // total)}%' if total else ''
                    progress(f'{title}:{pct} ({size // (1024*1024)} МБ)')
                    last = time.monotonic()
    if expected_size is not None and size != expected_size:
        raise RuntimeError(f'Загрузка {title} неполная ({size} из {expected_size} байт). Повторите установку.')
    progress('Проверяю контрольную сумму: ' + title)
    if _sha(partial) != expected_hash:
        os.remove(partial)
        raise RuntimeError(f'Контрольная сумма {title} не совпала. Файл удалён; повторите установку.')
    os.replace(partial, target)


def _download_model(progress):
    """При обрыве переключаемся на следующий источник, сохраняя докачку."""
    errors = []
    for index, (source, url) in enumerate(MODEL_SOURCES):
        progress(f"Подключаю источник модели: {source} (без VPN и прокси).")
        try:
            _download(url, MODEL, MODEL_SHA, progress,
                      f'модель {MODEL_NAME} ({MODEL_DOWNLOAD_LABEL})', MODEL_SIZE)
            return
        except Exception as exc:
            # Повторять у другого сервера бессмысленно при локальной ошибке диска.
            if isinstance(exc, OSError) and not isinstance(exc, urllib.error.URLError) and exc.errno in (
                    errno.ENOSPC, errno.EACCES, errno.EPERM, errno.EROFS):
                raise
            detail = str(exc).strip() or type(exc).__name__
            errors.append(f"{source}: {detail}")
            suffix = " Пробую следующий." if index + 1 < len(MODEL_SOURCES) else ""
            progress(f"Источник {source} не сработал: {detail}.{suffix}")
    raise RuntimeError('Не удалось скачать модель ни с одного источника. ' + ' | '.join(errors))


def нужен_ключ_cuda():
    """
    Нужно ли докачать библиотеки NVIDIA.

    Сборка у нас помечена как CUDA, а файлов cudart/cublas в папке нет -
    значит ключ нужно положить, иначе движок будет считать на процессоре
    (или не запустится вовсе). Возвращает True/False.
    """
    ключ = _ключ_для_cuda()
    return bool(ключ["нужно"]) and not ключ["есть"]


def докачать_ключ(progress=print):
    """
    Библиотеки NVIDIA больше не докачиваются.

    Арсенал ставит универсальную сборку Vulkan, которой они не нужны,
    поэтому функция просто говорит правду и ничего не скачивает.
    """
    progress('Библиотеки NVIDIA не нужны: движок ставится сборкой Vulkan, '
             'она работает и на NVIDIA, и на AMD без этих файлов.')
    return False


def _файл_занят(путь):
    """Занят ли файл другим процессом (на Windows запущенный .exe занят)."""
    if not os.path.isfile(путь):
        return False
    try:
        with open(путь, 'ab'):
            return False
    except (PermissionError, OSError):
        return True


def завершить_движки(progress=None):
    """
    Завершает все запущенные движки модели.

    Запущенный llama-server.exe (или llama-cli.exe) держит свои файлы, и
    Windows не даёт их заменить: «Отказано в доступе». Поэтому перед
    заменой движка завершаем их принудительно и ждём, пока файлы
    освободятся.
    """
    остановить_сервер()
    if os.name == 'nt':
        for имя in ('llama-server.exe', 'llama-cli.exe'):
            try:
                subprocess.run(['taskkill', '/F', '/IM', имя],
                               stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=20,
                               creationflags=getattr(subprocess,
                                                     'CREATE_NO_WINDOW', 0))
            except Exception as exc:
                if progress:
                    progress(f'Завершить {имя} не удалось: {exc}')
    else:
        try:
            subprocess.run(['pkill', '-f', 'llama-server'], timeout=10,
                           capture_output=True)
        except Exception:
            pass
    # Ждём, пока система отпустит файлы движка.
    папка = os.path.join(DATA, 'engine')
    файлы = [os.path.join(папка, 'llama-server.exe'),
             os.path.join(папка, 'llama-cli.exe'),
             os.path.join(папка, 'llama-server'),
             os.path.join(папка, 'llama-cli')]
    предел = time.time() + 20
    while time.time() < предел:
        if not any(_файл_занят(путь) for путь in файлы):
            return True
        time.sleep(0.5)
    if progress:
        progress('Файлы движка всё ещё заняты. Закройте Арсенал полностью '
                 '(диспетчер задач -> python.exe) и нажмите кнопку ещё раз.')
    return False


def _заменить_файл(путь, данные_источник, progress=None, попыток=6):
    """
    Заменяет файл с повторами: Windows иногда держит файл ещё мгновение
    после закрытия процесса, и одиночная попытка падает с «Отказано
    в доступе».
    """
    временный = путь + '.tmp'
    for номер in range(попыток):
        try:
            with open(временный, 'wb') as dst:
                shutil.copyfileobj(данные_источник, dst)
            os.replace(временный, путь)
            return True
        except (PermissionError, OSError) as exc:
            if номер == попыток - 1:
                raise RuntimeError(f'Не удалось заменить {os.path.basename(путь)}: '
                                   f'{exc}. Закройте Арсенал полностью и '
                                   'повторите.') from None
            if progress and номер == 0:
                progress(f'{os.path.basename(путь)} занят - освобождаю '
                         'и повторяю...')
            try:
                if os.path.isfile(временный):
                    os.remove(временный)
            except OSError:
                pass
            завершить_движки()
            time.sleep(1.0)
    return False


def переставить_движок(вариант='vulkan', progress=print):
    """
    Ставит ДРУГУЮ сборку движка, не трогая модель.

    Нужно, когда сборка CUDA не задействует видеокарту (старый драйвер):
    сборка Vulkan весит 22 МБ вместо 135 МБ, работает почти на любом
    драйвере и модель скачивать заново не нужно. Ничего не удаляем:
    файлы прежней сборки просто заменяются файлами новой.
    """
    if not _install_lock.acquire(blocking=False):
        progress('Установка уже выполняется.')
        return False
    try:
        if вариант not in GPU_BUILDS:
            progress(f'Неизвестная сборка: {вариант}')
            return False
        сведения = GPU_BUILDS[вариант]
        папка = os.path.join(DATA, 'engine')
        os.makedirs(папка, exist_ok=True)
        свободно = shutil.disk_usage(папка).free
        нужно = сведения.get('size') or 0
        if свободно < нужно + 300 * 1024 * 1024:
            progress('Недостаточно места: нужно около '
                     f'{(нужно + 300*1024*1024)//(1024*1024)} МБ, '
                     f'свободно {свободно//(1024*1024)} МБ.')
            return False
        progress('Движок: ' + сведения['label'])
        архив = os.path.join(DATA, сведения['zip'])
        _download(ENGINE_BASE + сведения['zip'], архив, сведения['sha'],
                  progress, 'движок ' + вариант)
        if сведения.get('runtime'):
            имя_файла, хеш, размер = сведения['runtime']
            архив_библ = os.path.join(DATA, имя_файла)
            progress('Скачиваю библиотеки CUDA (примерно 390 МБ)...')
            _download(ENGINE_BASE + имя_файла, архив_библ, хеш, progress,
                      'библиотеки CUDA', размер)
        progress('Распаковываю движок...')
        # Движок держит свои файлы, пока работает: без завершения замена
        # падает с «Отказано в доступе». Завершаем принудительно и ждём,
        # пока Windows отпустит файлы.
        progress('Освобождаю файлы движка (завершаю запущенные)...')
        освобождено = завершить_движки(progress)
        if not освобождено:
            progress('Проверю ещё раз во время распаковки.')
        with zipfile.ZipFile(архив) as z:
            записи = [i for i in z.infolist() if not i.is_dir()]
            вызовы = [i for i in записи
                      if os.path.basename(i.filename).lower()
                      in ('llama-cli.exe', 'llama-server.exe')]
            if not вызовы:
                progress('В архиве движка не нашлось программ запуска.')
                return False
            родители = {os.path.dirname(i.filename) for i in вызовы}
            нужные = [i for i in записи if os.path.dirname(i.filename)
                      in родители]
            for item in нужные:
                имя = os.path.basename(item.filename)
                if not имя or имя in ('.', '..'):
                    continue
                путь = os.path.join(папка, имя)
                with z.open(item) as src:
                    _заменить_файл(путь, src, progress)
        if сведения.get('runtime'):
            with zipfile.ZipFile(архив_библ) as z:
                for item in z.infolist():
                    if item.is_dir():
                        continue
                    имя = os.path.basename(item.filename)
                    if not имя:
                        continue
                    путь = os.path.join(папка, имя)
                    with z.open(item) as src:
                        _заменить_файл(путь, src, progress)
        if not движок_есть():
            progress('После распаковки движок не найден - сообщите мне.')
            return False
        # Записка о сборке: по ней Арсенал понимает, отдавать ли слои
        # видеокарте. Без неё модель считалась бы на процессоре.
        try:
            with open(os.path.join(папка, 'gpu.txt'), 'w',
                      encoding='utf-8') as f:
                f.write(вариант)
        except Exception:
            pass
        # Проверяем сразу: движок должен запускаться.
        итог = проверено_на_деле()
        progress('Проверка нового движка: ' + итог)
        if 'НЕ ЗАПУСТИЛСЯ' in итог:
            progress('Движок не запускается. Пришлите эти строки, разберусь.')
            return False
        progress(f'Готово: сборка {вариант} установлена. Модель осталась на '
                 'месте.')
        return True
    except Exception as exc:
        progress(f'Перестановка движка не удалась: {exc}')
        return False
    finally:
        _install_lock.release()


def install(progress=print):
    """По запросу пользователя устанавливает локальный движок и модель в папку программы."""
    if not _install_lock.acquire(blocking=False):
        raise RuntimeError('Установка уже выполняется.')
    try:
        if os.name != 'nt':
            raise RuntimeError('Автоустановка рассчитана на Windows 64 бит.')
        machine = (os.environ.get('PROCESSOR_ARCHITEW6432') or platform.machine()).lower()
        if machine in ('arm64', 'aarch64'):
            arch = 'arm64'
        elif machine in ('amd64', 'x86_64', 'x64'):
            arch = 'x64'
        else:
            raise RuntimeError(f'Неизвестная архитектура процессора: {machine}. Нужна 64-битная Windows.')
        os.makedirs(DATA, exist_ok=True)
        # Докачка учитывает уже загруженную часть модели.
        done = os.path.getsize(MODEL + '.part') if os.path.isfile(MODEL + '.part') else 0
        if os.path.isfile(MODEL) and os.path.getsize(MODEL) == MODEL_SIZE:
            done = MODEL_SIZE
        # Оставляем запас под временный файл, KV-кэш и файлы движка.
        needed = max(0, MODEL_SIZE - done) + 1024 * 1024 * 1024
        free = shutil.disk_usage(DATA).free
        if free < needed:
            raise RuntimeError('Недостаточно места на диске: освободите хотя бы '
                               f'{(needed + 1024*1024-1)//(1024*1024)} МБ и повторите.')
        progress('Сборка локальной нейросети: ' + ВЕРСИЯ)

        # Выбираем сборку движка: с видеокартой модель считает в разы
        # быстрее, чем на процессоре.
        # На ARM-процессорах (Windows on ARM) сборок с видеокартой нет -
        # там только процессорный вариант.
        вариант = выбор_движка() if arch == 'x64' else 'cpu'
        if вариант not in GPU_BUILDS:
            вариант = 'cpu'
        сведения = GPU_BUILDS[вариант]
        progress('Движок: ' + сведения['label'])

        filename = сведения['zip']
        archive = os.path.join(DATA, filename)
        _download(ENGINE_BASE + filename, archive, сведения['sha'],
                  progress, 'движок')

        # Для CUDA нужны библиотеки CUDA - без них движок не запустится.
        if сведения.get('runtime'):
            имя_файла, хеш, _размер = сведения['runtime']
            архив_cuda = os.path.join(DATA, имя_файла)
            progress('Скачиваю библиотеки CUDA (примерно 390 МБ)...')
            _download(ENGINE_BASE + имя_файла, архив_cuda, хеш, progress,
                      'библиотеки CUDA')
        progress('Устанавливаю движок llama.cpp...')
        engine_dir = os.path.join(DATA, 'engine')
        os.makedirs(engine_dir, exist_ok=True)
        def распаковать(архив, только_движок):
            with zipfile.ZipFile(архив) as z:
                entries = [i for i in z.infolist() if not i.is_dir()]
                if только_движок:
                    cli = [i for i in entries
                           if os.path.basename(i.filename).lower()
                           == 'llama-cli.exe']
                    if len(cli) != 1:
                        raise RuntimeError('В архиве движка не найден '
                                           'единственный llama-cli.exe.')
                    parent = os.path.dirname(cli[0].filename)
                    нужные = [i for i in entries
                              if os.path.dirname(i.filename) == parent]
                else:
                    нужные = entries          # библиотеки CUDA - все файлы
                for item in нужные:
                    name = os.path.basename(item.filename)
                    if not name or name in ('.', '..'):
                        raise RuntimeError('Неожиданный файл в архиве движка.')
                    # Сборка с видеокартой содержит большие библиотеки,
                    # поэтому предел поднят до 500 МБ.
                    if item.file_size > 500 * 1024 * 1024:
                        raise RuntimeError('Неожиданно большой файл в архиве.')
                    path = os.path.join(engine_dir, name)
                    with z.open(item) as src, open(path + '.tmp', 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    os.replace(path + '.tmp', path)

        распаковать(archive, только_движок=True)
        if сведения.get('runtime'):
            распаковать(архив_cuda, только_движок=False)
        if not движок_есть():
            raise RuntimeError('Не удалось установить llama-cli.exe.')
        # Помечаем, с какой сборкой работаем: по этой записи видно, есть
        # ли поддержка видеокарты, и сколько слоёв можно ей отдать.
        try:
            with open(os.path.join(engine_dir, 'gpu.txt'), 'w',
                      encoding='utf-8') as f:
                f.write(вариант)
        except Exception:
            pass
        progress('Движок установлен: ' + сведения['label'])
        _download_model(progress)
        progress('Установка завершена. Нажмите «Проверить нейросеть».')
    finally:
        _install_lock.release()


def _ключ_для_cuda(папка=None):
    """
    Библиотеки NVIDIA рядом с движком.

    Сборки CUDA в наборе больше нет - Арсенал ставит универсальную сборку
    Vulkan, которой эти библиотеки не нужны. Функция оставлена, потому что
    по ней отвечает проверка и старые сборки: она просто и честно говорит,
    что ничего докачивать не надо.
    """
    папка = папка or os.path.dirname(_файл_движка(_CLI_ИМЯ) or ENGINE)
    try:
        файлы = [имя.lower() for имя in os.listdir(папка)]
    except Exception:
        файлы = []
    есть = any('cudart' in имя or 'cublas' in имя for имя in файлы)
    return {'нужно': False, 'есть': есть,
            'подпись': 'не нужен: движок ставится сборкой Vulkan'}


def _похоже_на_устаревшую_сборку(путь_движка=None):
    """
    Движок собран старее нашей видеокарты?

    Видеокарты RTX 40 и старше вышли позже, чем многие сборки ggml-vulkan.
    Старая сборка такую карту не видит вовсе и честно пишет «0 Vulkan
    devices» - при этом драйвер может быть свежим. В этом случае лечит не
    драйвер, а ДРУГАЯ сборка движка.
    """
    папка = os.path.dirname(путь_движка or _файл_движка(_CLI_ИМЯ) or ENGINE)
    try:
        новее = os.path.getmtime(os.path.join(папка, 'ggml-vulkan.dll'))
    except OSError:
        return False
    if not новее:
        return False
    for имя, _мб in _сведения_о_видеокартах():
        низ = имя.lower()
        if ('rtx' in низ and any(цифра in низ for цифра in
                                 ('40', '50', '20'))) or 'arc' in низ:
            return True
    return False


def видит_ли_движок_видеокарту():
    """
    Спрашиваем САМ движок, видит ли он видеокарту.

    Запускаем llama-cli с пустой моделью: он печатает список своих
    устройств и выходит. Ничего не скачивается и не считается.
    Ключевой признак - строка «0 Vulkan devices»: движок видеокарту не
    видит, и никакие слои ей не достанутся.
    """
    движок = _файл_движка(_CLI_ИМЯ)
    if not движок:
        return None
    try:
        готово = subprocess.run([движок, '--version'],
                                capture_output=True, text=True, timeout=25,
                                cwd=os.path.dirname(движок),
                                creationflags=getattr(subprocess,
                                                      'CREATE_NO_WINDOW', 0))
        текст = ((готово.stdout or '') + (готово.stderr or '')).lower()
    except Exception:
        return None
    if '0 vulkan devices' in текст or 'no usable gpu' in текст:
        return False
    if 'vulkan' in текст or 'cuda' in текст or 'ggml_' in текст:
        # Устройства перечислены - значит видеокарта видна.
        return 'vulkan devices' in текст or 'cuda devices' in текст or \
               re.search(r'device\s*0:', текст) is not None
    return None


def запасная_сборка():
    """
    Какую сборку попробовать, если текущая не видит видеокарту.

    Возвращает 'cpu', если ничего другого предложить нельзя.
    """
    для_сборки = сведения_о_сборке()
    if для_сборки == 'vulkan':
        # Второй универсальной сборки нет, поэтому честный ответ - процессор.
        # Он медленнее, но работает всегда, и это лучше молчаливой тишины.
        return 'cpu'
    return 'vulkan'


def включить_видеокарту_сам(progress=print):
    """
    Пробует задействовать видеокарту без участия человека.

    Порядок: спросить движок, видит ли он карту; если нет - переставить
    сборку (одна замена, модель не трогаем); затем перезапустить движок и
    проверить по журналу, сколько слоёв реально ушло на видеокарту.
    Возвращает True, если видеокарта заработала.
    """
    if not движок_есть():
        progress('Движка нет: сначала установка.')
        return False
    сборка = сведения_о_сборке()
    if сборка not in ('cuda', 'vulkan'):
        progress('Стоит процессорная сборка - переставляю на сборку с '
                 'видеокартой.')
        вариант = выбор_движка()
        if вариант not in GPU_BUILDS:
            progress('Сборки с видеокартой для этого компьютера нет.')
            return False
        if not переставить_движок(вариант, progress):
            return False
        перезапустить_сервер()
        return где_считает_по_журналу().find('ВИДЕОКАРТА') > 0
    видит = видит_ли_движок_видеокарту()
    if видит is False:
        progress('Движок не видит видеокарту. Пробую другую сборку - '
                 'модель перекачивать не нужно.')
        другой = запасная_сборка()
        if другой not in GPU_BUILDS:
            progress('Другой сборки нет. Видеокарта останется не '
                     'задействованной; считать будет процессор.')
            return False
        if not переставить_движок(другой, progress):
            return False
        progress('Проверяю новую сборку...')
        перезапустить_сервер()
        return где_считает_по_журналу().find('ВИДЕОКАРТА') > 0
    progress('Движок видеокарту видит - перезапускаю его с новыми '
             'настройками.')
    перезапустить_сервер()
    итог = где_считает_по_журналу()
    progress(итог)
    return 'ВИДЕОКАРТА' in итог


def проверено_на_деле():
    """
    Проверка без единого вопроса: движок действительно запускается.

    Запускаем llama-cli с ключом --version - модель для этого не нужна,
    ответ приходит за доли секунды. Так сразу видно, что файл движка цел и
    что библиотеки для видеокарты нашлись.
    """
    движок = _файл_движка(_CLI_ИМЯ)
    if not движок:
        return "Движок на деле: проверить нечем - llama-cli не найден"
    try:
        запуск = subprocess.run(
            [движок, '--version'], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=60,
            cwd=os.path.dirname(движок),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        return ("Движок на деле: НЕ ЗАПУСТИЛСЯ за 60 секунд. "
                "Переустановите нейросеть.")
    except Exception as exc:
        return f"Движок на деле: НЕ ЗАПУСТИЛСЯ ({exc})"
    вывод = ((запуск.stdout or '') + (запуск.stderr or '')).strip()
    строки = [с.strip() for с in вывод.splitlines() if с.strip()]
    версия = next((с for с in строки if 'version' in с.lower()), '')
    if запуск.returncode == 0:
        итог = "Движок на деле: запускается"
        if версия:
            итог += f" ({версия[:100]})"
        # Если движок сам пишет про CUDA - видеокарта точно задействуется.
        if 'cuda' in вывод.lower():
            итог += "; видеокарта видна движку (CUDA)"
        return итог
    низ = вывод.lower()
    причина = ("не хватает библиотек NVIDIA - переустановите нейросеть"
               if ('cuda' in низ or 'cudart' in низ or 'cublas' in низ
                   or '.dll' in низ)
               else "файл движка повреждён - переустановите нейросеть")
    последняя = строки[-1][:150] if строки else 'без текста'
    return (f"Движок на деле: файл есть, но НЕ ЗАПУСТИЛСЯ (код "
            f"{запуск.returncode}) - {причина}. Ошибка: {последняя}")


def _файлы_движка_с_видеокартой():
    """
    Есть ли в папке движка файлы поддержки видеокарты.

    Сборка Vulkan приносит с собой ggml-vulkan.dll. Если её нет, значит
    лежит процессорная сборка: сколько слоёв ей ни заказывай, видеокарту
    она не возьмёт.
    """
    папка = os.path.dirname(_файл_движка(_CLI_ИМЯ) or ENGINE)
    try:
        файлы = [имя.lower() for имя in os.listdir(папка)]
    except Exception:
        return False
    return any('vulkan' in имя or 'cuda' in имя or 'cublas' in имя
               for имя in файлы)


def загруженность_модели_на_gpu():
    """
    Сколько слоёв модели отдать видеокарте. 0 - считать на процессоре.

    Ключевое: НЕ -1. В этом самом месте была причина «offloaded 0/37» -
    видеокарта не получала ни одного слоя, и модель считала на процессоре.
    В llama.cpp отрицательное -ngl означает не «сколько поместится», а
    «сколько задано по умолчанию», то есть ноль для сборок CUDA и Vulkan.
    Поэтому считаем нужное число сами:

      * число слоёв модели берём из её же файла (по заголовку GGUF);
      * если видеопамяти заведомо мало (менее 6 ГБ, определяем до загрузки
        модели), оставляем 0 - на такой карте выигрыша не будет.
    """
    if сведения_о_сборке() not in ('cuda', 'vulkan'):
        return 0
    if not _файлы_движка_с_видеокартой():
        # Записка говорит «с видеокартой», а файлов поддержки нет: это
        # процессорная сборка. Дать ей слои бессмысленно.
        return 0
    # Видеопамять проверяем ДО загрузки модели, но осторожно: Windows
    # отдаёт её в 32-битном поле, и у карт с 8 ГБ и больше оно переполняется.
    # У RTX 4070 с её 12 ГБ журнал показывает 4095 МБ - то есть ровно
    # потолок поля. Поэтому «4095 и больше» считаем признаком большой карты,
    # а мало памяти - только 2-4 ГБ.
    for имя, мб in _сведения_о_видеокартах():
        if any(слово in имя.lower() for слово in ('nvidia', 'radeon', 'arc')):
            # 4095 - потолок поля (карта на 4 ГБ и больше); 0 - объём не
            # прочитался. И то и другое НЕ повод отказывать видеокарте.
            # Отказываем только при настоящих 2-3 ГБ.
            if 0 < мб < 4095:
                return 0
            break
    слоёв = слоёв_в_модели()
    if слоёв:
        return слоёв
    # Число слоёв прочитать не удалось (нестандартный файл модели). Тогда
    # просим заведомо больше, чем бывает слоёв: любое положительное число
    # движок понимает как «столько слоёв», и лишние он просто не возьмёт.
    # Ноль здесь был бы худшим ответом - он снова уводил модель на процессор.
    return 999


def слоёв_в_модели(путь=None):
    """
    Сколько слоёв (блоков) в файле GGUF - читаем из заголовка файла.

    Нужно, чтобы передать движку точное число слоёв для видеокарты: если
    передать «все», а движок поймёт это как «по умолчанию» (ноль), модель
    молча уедет на процессор.
    """
    путь = путь or (MODEL if selected_model_available() else LEGACY_MODEL)
    try:
        import struct
        with open(путь, 'rb') as f:
            if f.read(4) != b'GGUF':
                return 0
            версия = struct.unpack('<I', f.read(4))[0]
            if версия not in (2, 3):
                return 0
            счётчики, словарь = struct.unpack('<QQ', f.read(16))

            def строка():
                длина = struct.unpack('<Q', f.read(8))[0]
                return f.read(длина).decode('utf-8', 'replace')

            def значение(вид):
                # 4=UINT32 5=INT32 10=UINT64 11=INT64, остальное пропускаем
                if вид in (0, 1, 7):
                    return struct.unpack('<B', f.read(1))[0]
                if вид in (2, 3):
                    return struct.unpack('<H', f.read(2))[0]
                if вид in (4, 5, 6):
                    return struct.unpack('<I', f.read(4))[0]
                if вид in (10, 11, 12):
                    return struct.unpack('<Q', f.read(8))[0]
                if вид == 8:
                    return строка()
                if вид == 9:
                    вид_элемента, длина = struct.unpack('<IQ', f.read(12))
                    for _ in range(длина):
                        значение(вид_элемента)
                    return 0
                raise ValueError(f'неизвестный тип {вид}')

            for _ in range(словарь):
                ключ = строка()
                вид = struct.unpack('<I', f.read(4))[0]
                получено = значение(вид)
                if ключ == 'llama.block_count':
                    return int(получено or 0)
        return 0
    except Exception:
        return 0


# ==================== ПОСТОЯННЫЙ СЕРВЕР МОДЕЛИ ====================
# Раньше на каждый вопрос запускался новый llama-cli: модель заново
# читалась с диска (5 ГБ), и ответ начинался через 10-60 секунд.
# Теперь можно держать llama-server в памяти: модель грузится один раз,
# а дальше отвечает сразу.

SERVER = os.path.join(DATA, 'engine', 'llama-server.exe' if os.name == 'nt'
                      else 'llama-server')
SERVER_ПОРТ = 8770
# Журнал движка: туда попадает всё, что llama-server пишет о загрузке модели
# и о том, на чём она считается.
ЖУРНАЛ_СЕРВЕРА = os.path.join(DATA, 'engine', 'server.log')
_server_lock = threading.Lock()
_server_процесс = None
_server_готов = [False]


def сервер_есть():
    """Установлен ли движок, умеющий работать сервером."""
    return bool(_файл_движка(_SERVER_ИМЯ))


def _сервер_отвечает(порт=None):
    """Проверяет, отвечает ли уже запущенный сервер."""
    порт = порт or SERVER_ПОРТ
    try:
        req = urllib.request.Request(
            f'http://127.0.0.1:{порт}/health', headers={'User-Agent': 'arsenal'})
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(req, timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def запустить_сервер(тихо=False):
    """
    Поднимает llama-server с моделью в памяти. Возвращает True/False.

    Модель остаётся загруженной, поэтому следующие вопросы обрабатываются
    без повторного чтения файла с диска.
    """
    global _server_процесс
    if not сервер_есть():
        if not тихо:
            print('[Мозг] Движок-сервер не установлен: переустановите '
                  'нейросеть кнопкой в настройках.')
        return False
    if _сервер_отвечает():
        _server_готов[0] = True
        return True
    with _server_lock:
        if _сервер_отвечает():
            _server_готов[0] = True
            return True
        модель = MODEL if selected_model_available() else LEGACY_MODEL
        if not os.path.isfile(модель):
            return False
        аргументы = [_файл_движка(_SERVER_ИМЯ) or SERVER, '-m', модель,
                     '-c', '2048', '-t',
                     str(max(1, min(8, os.cpu_count() or 1))),
                     '--port', str(SERVER_ПОРТ), '--host', '127.0.0.1',
                     '--no-warmup', '--jinja']
        слоёв = загруженность_модели_на_gpu()
        if слоёв:
            аргументы += ['-ngl', str(слоёв)]
        окружение = {k: v for k, v in os.environ.items()
                     if not k.startswith('LLAMA_ARG_')}
        # Журнал движка пишем в файл: по нему видно, положил ли движок слои
        # модели на видеокарту или считает на процессоре. Без этого приходится
        # гадать, откуда медленные ответы.
        журнал = None
        try:
            os.makedirs(DATA, exist_ok=True)
            журнал = open(ЖУРНАЛ_СЕРВЕРА, 'w', encoding='utf-8', errors='replace')
        except Exception:
            журнал = None
        try:
            _server_процесс = subprocess.Popen(
                аргументы, stdin=subprocess.DEVNULL,
                stdout=журнал or subprocess.DEVNULL,
                stderr=subprocess.STDOUT if журнал else subprocess.DEVNULL,
                cwd=os.path.dirname(_файл_движка(_SERVER_ИМЯ) or SERVER),
                env=окружение,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except Exception as exc:
            if not тихо:
                print(f'[Мозг] Не удалось запустить сервер модели: {exc}')
            return False
        finally:
            if журнал is not None:
                try:
                    журнал.close()      # дочерний процесс держит свой дескриптор
                except Exception:
                    pass
        # Ждём готовности: загрузка модели с диска занимает время, но
        # происходит ОДИН раз за всё время работы Арсенала.
        предел = time.time() + 120
        while time.time() < предел:
            if _сервер_отвечает():
                _server_готов[0] = True
                if not тихо:
                    print('[Мозг] Локальная модель загружена и готова.')
                return True
            if _server_процесс.poll() is not None:
                break
            time.sleep(0.5)
    return False


def прогреть_сервер(тихо=True):
    """
    Заранее поднимает сервер с моделью в памяти.

    Без этого первый вопрос после запуска Арсенала ждёт загрузки модели с
    диска (10-60 секунд). С прогревом модель уже в памяти, и первый же
    вопрос отвечается за секунды.
    """
    if not сервер_есть() or not available():
        if not тихо:
            print('[Мозг] Прогрев не нужен: движок или модель не установлены.')
        return False
    if _сервер_отвечает():
        _server_готов[0] = True
        if not тихо:
            print('[Мозг] Модель уже в памяти.')
        return True
    if not тихо:
        print('[Мозг] Загружаю модель в память заранее - первый вопрос будет '
              'быстрым.')
    готово = запустить_сервер(тихо=тихо)
    if готово and not тихо:
        print('[Мозг] Модель в памяти, отвечаю сразу.')
    return готово


def где_считает_по_журналу():
    """
    Что говорит сам движок: посчитал ли он модель на видеокарте.

    Читаем последний журнал llama-server. Возвращает строку для журнала
    Арсенала. Нужно, чтобы не гадать: «Движок на деле: запускается» ещё не
    значит, что слои ушли на видеокарту.
    """
    try:
        if not os.path.isfile(ЖУРНАЛ_СЕРВЕРА):
            return ("Где считает по журналу движка: журнала нет - сервер ещё "
                    "не запускался на этом компьютере")
        with open(ЖУРНАЛ_СЕРВЕРА, 'r', encoding='utf-8', errors='replace') as f:
            текст = f.read()[-200000:]
    except Exception as exc:
        return f"Где считает по журналу движка: прочитать не удалось ({exc})"
    низ = текст.lower()
    # Главный признак - ЧИСЛО слоёв, отданных видеокарте. Слова «CUDA» или
    # «Vulkan» в журнале ничего не доказывают: движок может их упомянуть и
    # не взять ни одного слоя, считая всё на процессоре.
    найдено = re.findall(r'offloaded\s+(\d+)/(\d+)\s+(?:repeating\s+)?layers',
                         текст, re.IGNORECASE)
    if not найдено:
        найдено = re.findall(r'offloaded\s+(\d+)/(\d+)\s+layers\s+to\s+GPU',
                             текст, re.IGNORECASE)
    if найдено:
        смещено, всего = (int(x) for x in найдено[-1])
        if всего and смещено == 0:
            if ('0 vulkan devices' in низ or 'no vulkan' in низ
                    or 'found 0' in низ or 'no usable gpu' in низ):
                return (f"Где считает по журналу движка: ПРОЦЕССОР - на "
                        f"видеокарту ушло 0 из {всего} слоёв, и движок не "
                        "нашёл ни одного устройства видеокарты. Это значит, что "
                        "установленная сборка (ggml-vulkan.dll) видит только "
                        "процессор и не может добраться до видеокарты: нужен "
                        "свежий драйвер NVIDIA с сайта производителя")
            return (f"Где считает по журналу движка: ПРОЦЕССОР - на видеокарту "
                    f"ушло 0 из {всего} слоёв. Видеокарта не задействована, "
                    "поэтому медленно")
        if всего and смещено >= всего:
            return ("Где считает по журналу движка: ВИДЕОКАРТА"
                    f" (слоёв на видеокарте: {смещено} из {всего})")
        return ("Где считает по журналу движка: частично видеокарта"
                f" (слоёв {смещено} из {всего}) - остальное считает "
                "процессор")
    if 'cuda' in низ and ('buffer size' in низ or 'found' in низ):
        # Так пишет старая сборка CUDA: она ещё может стоять у пользователя.
        return "Где считает по журналу движка: ВИДЕОКАРТА (CUDA)"
    if 'vulkan' in низ and ('buffer size' in низ or 'device' in низ):
        return "Где считает по журналу движка: ВИДЕОКАРТА (Vulkan)"
    if 'offloaded' in низ:
        return "Где считает по журналу движка: частично видеокарта"
    if 'load_tensors' in низ or 'llama_model_load' in низ:
        return ("Где считает по журналу движка: ПРОЦЕССОР - движок не взял "
                "видеокарту. Пришлите мне файл engine/server.log")
    if not текст.strip():
        return "Где считает по журналу движка: журнал пуст"
    return ("Где считает по журналу движка: не понял по записям, пришлите "
            "файл engine/server.log")


def замер_генерации(модель_имя=None, вопрос='Назови столицу Франции.'):
    """
    Прямой замер генерации: сколько токенов в секунду даёт движок.

    Спрашиваем сервер напрямую и читаем его же цифры из ответа. Возвращает
    пару строк для журнала.
    """
    строки = []
    if not сервер_есть():
        return ["Замер генерации: движок-сервер не установлен"]
    if not (_сервер_отвечает() or запустить_сервер(тихо=True)):
        return ["Замер генерации: сервер не поднялся (модель не в памяти)"]
    тело = {
        'model': 'arsenal',
        'messages': _без_рассуждений([
            {'role': 'user', 'content': вопрос}]),
        'temperature': 0.3,
        'max_tokens': 96,
        'stream': False,
    }
    try:
        данные = json.dumps(тело).encode('utf-8')
        req = urllib.request.Request(
            f'http://127.0.0.1:{SERVER_ПОРТ}/v1/chat/completions',
            data=данные,
            headers={'Content-Type': 'application/json',
                     'User-Agent': 'arsenal'})
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        начало = time.time()
        with op.open(req, timeout=600) as r:
            ответ = json.loads(r.read().decode('utf-8', 'replace'))
        секунды = time.time() - начало
        текст = ((ответ.get('choices') or [{}])[0]
                 .get('message', {}).get('content', '') or '')
        текст = _clean_answer(текст)
        токенов = ((ответ.get('usage') or {}).get('completion_tokens') or 0)
        строки.append(f"Замер генерации: ответ за {секунды:.1f} с, "
                      f"слов в ответе: {len(текст.split())}")
        if токенов and секунды > 0:
            строки.append(f"Скорость: {токенов / секунды:.1f} токена в "
                          f"секунду (сам движок через сервер)")
        строки.append(f"  ответ: {текст[:160]}")
        строки.append(где_считает_по_журналу())
    except Exception as exc:
        строки.append(f"Замер генерации не удался: {exc}")
    return строки


def перезапустить_сервер():
    """
    Перезапускает движок, чтобы новые настройки вступили в силу.

    Модель загружается в память при старте, поэтому после замены движка
    или файла модели старый процесс продолжает считать по-старому. Только
    перезапуск делает так, чтобы новый движок действительно взял видеокарту.
    """
    try:
        остановить_сервер()
    except Exception:
        pass
    время = time.time() + 20
    while time.time() < время and _сервер_отвечает():
        time.sleep(0.5)
    return запустить_сервер(тихо=True)


def остановить_сервер():
    """
    Останавливает сервер модели (освобождает память).

    Если сервер запущен не нами (например, остался от прошлого запуска
    Арсенала), нашего процесса у нас нет - и без добивания старый движок
    продолжал бы считать по старым настройкам, а мы бы этого не замечали.
    """
    global _server_процесс
    _server_готов[0] = False
    if _server_процесс is None:
        if _сервер_отвечает():
            завершить_движки()
        return
    try:
        _server_процесс.terminate()
        _server_процесс.wait(timeout=5)
    except Exception:
        try:
            _server_процесс.kill()
        except Exception:
            pass
    _server_процесс = None


# Просьба к модели отвечать предельно коротко. Проверка показала: длина
# ответа и есть главная причина задержки - каждый лишний знак считается на
# видеокарте отдельно. Короткий ответ - и секунды меньше, и голосу легче.
# Просьба, которая добавляется к КАЖДОМУ вопросу. Раньше здесь стояло «одним
# коротким предложением», и это перебивало персону: в итоге ответы приходили
# в одно предложение, сколько бы персона ни просила два-три.
КОРОТКО_ПРОСЬБА = (" Отвечай по-русски без вступлений: примерно 30-50 слов, "
                   "обычно три предложения. После главного факта добавь "
                   "подробность, которая помогает понять тему. "
                   "/no_think")

# Признак развёрнутого ответа: если он есть в переписке, длину НЕ ограничиваем.
_ПОДРОБНАЯ_ПРОСЬБА = ("около 85 слов", "раскрой ответ подробнее",
                      "пять-шесть предложений", "подробно: четыре")

# Режим рассуждений Qwen3: модель сначала долго «думает» про себя, и это
# время заметно даже на видеокарте. Для голосового ответа рассуждения не
# нужны вовсе.
РАССУЖДЕНИЯ = [False]


def рассуждения_включены():
    """Нужно ли модели рассуждать перед ответом (по умолчанию - нет)."""
    return bool(РАССУЖДЕНИЯ[0])


def задать_рассуждения(состояние):
    """Включает/выключает режим рассуждений Qwen3."""
    РАССУЖДЕНИЯ[0] = bool(состояние)
    return РАССУЖДЕНИЯ[0]


def _без_рассуждений(сообщения):
    """Добавляет /no_think, если рассуждения выключены (один раз)."""
    if рассуждения_включены():
        return [dict(м) for м in сообщения or []]
    итог = []
    for сообщение in сообщения or []:
        сообщение = dict(сообщение)
        if сообщение.get('role') == 'user':
            текст = str(сообщение.get('content', ''))
            if '/no_think' not in текст:
                текст = текст.rstrip() + ' /no_think'
            сообщение['content'] = текст
        итог.append(сообщение)
    return итог


def _просят_подробно(сообщения):
    """Ответ просили раскрыть? Тогда ограничивать его длину нельзя."""
    for сообщение in сообщения or []:
        текст = str(сообщение.get('content', '')).lower()
        if any(признак in текст for признак in _ПОДРОБНАЯ_ПРОСЬБА):
            return True
    return False


def _попросить_короче(сообщения):
    """
    Добавляет к вопросу просьбу отвечать по сути (один раз).

    В подробном режиме ничего не добавляет: там нужен развёрнутый ответ, а
    «два предложения» его бы обрезали.
    """
    if _просят_подробно(сообщения):
        return [dict(сообщение) for сообщение in (сообщения or [])]
    итог = []
    for сообщение in сообщения or []:
        сообщение = dict(сообщение)
        if сообщение.get('role') == 'user':
            текст = str(сообщение.get('content', ''))
            if '30-50 слов' not in текст:
                текст = текст.rstrip() + КОРОТКО_ПРОСЬБА
            сообщение['content'] = текст
        итог.append(сообщение)
    return итог


def _спросить_сервер(сообщения, таймаут=120):
    """Задаёт вопрос уже загруженной модели через её сервер."""
    тело = {
        'model': 'arsenal',
        'messages': _без_рассуждений(_попросить_короче(сообщения)),
        'temperature': 0.3,
        # 96 токенов - это примерно одно предложение. На 30-50 слов нужно
        # около 120 токенов; запас 360 - чтобы модель не оборвала ответ
        # на полуслове, если решит сказать больше.
        # Подробный ответ - около 85 слов, это до 220 токенов, запас 600.
        'max_tokens': (600 if _просят_подробно(сообщения) else 360),
        'stream': False,
    }
    данные = json.dumps(тело).encode('utf-8')
    req = urllib.request.Request(
        f'http://127.0.0.1:{SERVER_ПОРТ}/v1/chat/completions',
        data=данные,
        headers={'Content-Type': 'application/json', 'User-Agent': 'arsenal'})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=таймаут) as r:
        ответ = json.loads(r.read().decode('utf-8', 'replace'))
    текст = (ответ.get('choices') or [{}])[0].get('message', {}).get('content', '')
    return _clean_answer(текст or '')


def ask_быстро(сообщения, таймаут=120):
    """
    Быстрый ответ локальной модели.

    Сначала пробует постоянный сервер (модель уже в памяти), и только
    если его нет - обычный запуск отдельным процессом.
    """
    if сервер_есть():
        try:
            if _сервер_отвечает() or запустить_сервер(тихо=True):
                ответ = _спросить_сервер(сообщения, таймаут)
                if ответ:
                    return ответ
        except Exception as exc:
            print(f'[Мозг] Сервер модели не ответил: {exc}')
    return ask(сообщения)


def самопроверка(с_замером=True):
    """
    Полная проверка локальной Qwen. Возвращает список строк для журнала.

    Проверяет по порядку всё, что может сломаться:
      1) файл модели - есть ли, того ли размера;
      2) движок - llama-cli (обычный запуск) и llama-server (быстрый);
      3) с какой сборкой работаем: процессор или видеокарта;
      4) какие видеокарты видит система и сколько слоёв уйдёт на них;
      5) пробный вопрос с замером времени - и через сервер, и обычным
         путём, чтобы было видно, ускорение действительно работает.
    """
    строки = []
    быстрый_ок = None
    обычный_ок = None
    медленно = False
    лучшее_время = None
    строки.append("=== ПРОВЕРКА ЛОКАЛЬНОЙ QWEN ===")

    # --- 1. модель ---
    if selected_model_available():
        строки.append(f"Модель: {MODEL_NAME} - на месте")
        строки.append(f"  файл: {MODEL} ({MODEL_SIZE/1024**3:.1f} ГБ)")
    elif os.path.isfile(MODEL):
        размер = os.path.getsize(MODEL)
        строки.append(f"Модель: {MODEL_NAME} - файл есть, но размер другой "
                      f"({размер/1024**3:.1f} ГБ вместо "
                      f"{MODEL_SIZE/1024**3:.1f} ГБ). Скачивание не "
                      f"завершилось - нажмите установку ещё раз.")
    elif (os.path.isfile(ENGINE) and os.path.isfile(LEGACY_MODEL)
          and os.path.getsize(LEGACY_MODEL) == LEGACY_MODEL_SIZE):
        строки.append("Модель: новой Qwen3 нет, работает старый резерв "
                      "Qwen2.5-1.5B (слабее и медленнее)")
    else:
        строки.append("Модель: НЕ УСТАНОВЛЕНА - нажмите кнопку установки "
                      "в блоке «МОЗГ»")

    # --- 2. движки ---
    строки.append(f"Обычный движок (llama-cli): "
                  f"{'есть' if движок_есть() else 'НЕТ - нажмите установку'}")
    if сервер_есть():
        строки.append("Быстрый движок (llama-server): есть")
    else:
        строки.append("Быстрый движок (llama-server): НЕТ - работает только "
                      "медленный путь (переустановите нейросеть)")
    if движок_есть():
        строки.append(проверено_на_деле())

    # --- 3. сборка ---
    сборка = подходит_для_видеокарты()
    if сборка in ("cuda", "vulkan"):
        # Раньше здесь было написано «расчёт на ВИДЕОКАРТЕ» только потому,
        # что сборка помечена как видеокарточная. Это неправда: судя по
        # журналу, при этом на видеокарту уходило 0 слоёв. Теперь пишем то,
        # что действительно произойдёт.
        отдадим = загруженность_модели_на_gpu()
        if отдадим:
            строки.append(f"Сборка движка: {сборка} - видеокарте отдаётся "
                          f"{отдадим} слоёв")
        else:
            строки.append(f"Сборка движка: {сборка} - но видеокарте уйдёт "
                          "0 слоёв, считать будет процессор")
        if сборка == "cuda":
            ключ = _ключ_для_cuda()
            строки.append(f"Ключ CUDA: {ключ['подпись']}")
            if ключ["нужно"] and not ключ["есть"]:
                строки.append("  ВНИМАНИЕ: движку не хватает библиотек NVIDIA. "
                              "Ответы могут идти медленно или не идти "
                              "совсем - переустановите нейросеть.")
    elif сборка == "cpu":
        строки.append("Сборка движка: cpu - расчёт на ПРОЦЕССОРЕ "
                      "(медленно; переустановите нейросеть, чтобы "
                      "использовать видеокарту)")
    elif движок_есть():
        строки.append("Сборка движка: не определена (записка о сборке "
                      "пропала; переустановите нейросеть)")
    else:
        строки.append("Сборка движка: не определена (движок не установлен)")

    # --- 4. видеокарты ---
    видеокарты = _сведения_о_видеокартах()
    if видеокарты:
        for имя, мб in видеокарты:
            if мб and мб < 6000 and ('4070' in имя or '4060' in имя
                                     or '3060' in имя or '3070' in имя
                                     or '3080' in имя):
                # Windows отдаёт объём 32-битным числом, и у карт с 8+ ГБ
                # оно переполняется: 12 ГБ превращаются в 4095 МБ. На выбор
                # сборки это не влияет, но лучше сказать правду.
                память = (f", {мб} МБ (Windows показывает объём неточно: "
                          f"у этой карты не меньше 8 ГБ)")
            else:
                память = f", {мб} МБ памяти" if мб else ""
            строки.append(f"Видеокарта: {имя}{память}")
        строки.append(f"Подходящая сборка для этого компьютера: "
                      f"{выбор_движка()}")
        драйвер = драйвер_для_cuda()
        if any('nvidia' in имя.lower() for имя, _мб in видеокарты):
            # Версия драйвера по-прежнему полезна: видно, свежий ли он.
            строки.append(f"Драйвер NVIDIA: {драйвер['подпись']}")
        if сборка == "cuda":
            строки.append("  СОВЕТ: стоит старая сборка CUDA. В наборе Арсенала "
                          "теперь одна универсальная сборка Vulkan - "
                          "переустановите нейросеть, модель качать не нужно.")
        слоёв = загруженность_модели_на_gpu()
        if слоёв:
            строки.append(f"Видеокарте будет отдано слоёв: {слоёв}")
        elif сборка in ("cuda", "vulkan"):
            строки.append("Видеокарте будет отдано 0 слоёв: либо в сборке нет "
                          "файлов поддержки видеокарты (ggml-vulkan.dll), либо "
                          "видеокарта совсем слабая")
    else:
        строки.append("Видеокарт не видно: считать будет процессор")

    # --- 5. проверка ответом и замер ---
    if not available():
        строки.append("")
        строки.append("ИТОГ: проверять ответ нечем - модель не установлена.")
        return строки

    вопрос = [
        {"role": "system", "content":
         "Ты голосовой помощник. Ответь по-русски кратко, одним предложением."},
        {"role": "user", "content": "Назови столицу Франции. Ответь кратко."},
    ]

    if с_замером:
        строки.append("")
        строки.append("Пробный вопрос: «Назови столицу Франции»")
        строки.append("(первый ответ может быть дольше: модель грузится "
                      "в память)")
        if сервер_есть() and not _сервер_отвечает():
            строки.append("Модель ещё не в памяти: сейчас загрузится - это "
                          "самая долгая часть, в обычной работе она уже "
                          "сделана заранее")

        # быстрый путь - через постоянный сервер
        холодно = сервер_есть() and not _сервер_отвечает()
        if сервер_есть():
            начало = time.time()
            try:
                ответ = ask_быстро(вопрос)
                секунды = time.time() - начало
                пояснение = (" (сюда входит загрузка модели в память)"
                            if холодно else "")
                строки.append(f"Быстрый путь (сервер): {секунды:.1f} с"
                              + пояснение)
                if холодно:
                    строки.append("  Сейчас в это время вошла загрузка модели "
                                  "в память - при запуске Арсенал делает это "
                                  "заранее (кнопка «Перезапустить Арсенал»), "
                                  "поэтому в обычной работе этой задержки "
                                  "нет. Повторите проверку: второй раз будет "
                                  "чистое время ответа.")
                строки.append(f"  ответ: {ответ[:200]}")
                быстрый_ок = bool(ответ)
                if быстрый_ок:
                    лучшее_время = min(лучшее_время or секунды, секунды)
                if "париж" in ответ.lower():
                    строки.append("  ответ верный - модель работает")
                else:
                    строки.append("  ответ получен, но проверьте смысл - "
                                  "модель работает")
                if секунды >= 0.2:
                    строки.append(f"  скорость: "
                                  f"{len(ответ)/секунды:.0f} знаков в секунду")
            except Exception as exc:
                быстрый_ок = False
                строки.append(f"Быстрый путь не сработал: {exc}")
                строки.append("  Арсенал сам переключится на обычный запуск")

        # обычный путь - отдельный процесс (как раньше)
        начало = time.time()
        try:
            ответ = ask(вопрос)
            секунды = time.time() - начало
            строки.append(f"Обычный путь (новый процесс): {секунды:.1f} с")
            строки.append("  (в этом времени модель каждый раз читается с "
                          "диска заново - в обычной работе этот путь нужен "
                          "только как запасной)")
            строки.append(f"  ответ: {ответ[:200]}")
            обычный_ок = bool(ответ)
            if обычный_ок:
                лучшее_время = min(лучшее_время or секунды, секунды)
            if "париж" in ответ.lower():
                строки.append("  ответ верный - модель работает")
        except Exception as exc:
            обычный_ок = False
            строки.append(f"Обычный путь не сработал: {exc}")
            строки.append("  ЭТО ОШИБКА: локальная модель не отвечает. "
                          "Пришлите эти строки разработчику.")

    if лучшее_время and лучшее_время > 8:
        медленно = True
        строки.append("")
        строки.append(f"ВНИМАНИЕ: даже самый быстрый путь занял "
                      f"{лучшее_время:.1f} с. На видеокарте норма - 1-3 "
                      "секунды. Похоже, модель считает на процессоре - "
                      "смотрите строки ниже.")

    if с_замером and сервер_есть():
        строки.append("")
        строки.extend(замер_генерации())
        строки.append(f"Рассуждения модели: "
                      f"{'включены (медленнее)' if рассуждения_включены() else 'выключены (быстрее)'}")
        где = где_считает_по_журналу()
        строки.append(где)
        if 'ПРОЦЕССОР' in где:
            строки.append("СОВЕТ: переставьте движок на сборку CUDA - "
                          "драйвер видеокарты свежий, и CUDA работает с ним "
                          "напрямую, без Vulkan. Кнопка в блоке «МОЗГ».")
        elif 'частично' in где:
            строки.append("СОВЕТ: видеокарте не хватает памяти под все слои. "
                          "Можно закрыть лишние программы или взять модель "
                          "поменьше - ответы станут быстрее.")

    строки.append("")
    if not available():
        строки.append("ИТОГ: локальная Qwen не готова - смотрите строки выше.")
    elif быстрый_ок or обычный_ок:
        строки.append("ИТОГ: локальная Qwen рабочая.")
        if медленно:
            строки.append("Но отвечает медленно. Смотрите строку «Где считает "
                          "по журналу движка»: если там ПРОЦЕССОР - "
                          "переставьте движок на другую сборку (кнопка в "
                          "блоке «МОЗГ»).")
    else:
        строки.append("ИТОГ: ЭТО ОШИБКА - модель установлена, но на вопрос не "
                      "ответила. Пришлите эти строки, разберусь.")
    return строки


def _clean_answer(text):
    """Удаляет скрытые блоки Qwen3 и служебные токены до показа/озвучки."""
    answer = str(text or "").replace('[end of text]', '').strip()
    answer = re.sub(r'<think>.*?(?:</think>|$)', '', answer,
                    flags=re.IGNORECASE | re.DOTALL)
    answer = re.sub(r'</?think>', '', answer, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', answer).strip()


def ask(messages, timeout=300):
    if not available():
        raise RuntimeError('Локальная модель не установлена. Нажмите «Скачать нейросеть» в настройках.')
    model_path = MODEL
    use_legacy = not selected_model_available()
    if use_legacy:
        model_path = LEGACY_MODEL
        print("[Мозг] Новая Qwen3 ещё не скачана; временно использую прежнюю Qwen 1.5B.")
    systems = [str(m.get('content', '')) for m in messages if m.get('role') == 'system']
    users = [str(m.get('content', '')) for m in messages if m.get('role') == 'user']
    if not users:
        raise RuntimeError('В запросе нет вопроса.')
    # Для Qwen3 используем компактную инструкцию и отключаем длинное
    # рассуждение: быстрее прогрев контекста и короче голосовой ответ.
    if not use_legacy:
        systems = [(
            "Ты — голосовой помощник Арсенал. Отвечай по-русски, сразу по сути, "
            "одним-двумя короткими предложениями. Не добавляй вступлений и "
            "подробностей, если их не просили. Не показывай ход рассуждений. "
            "Если не уверен — скажи прямо.")]
        users[-1] = users[-1].rstrip() + ' /no_think'
    if not _inference_lock.acquire(timeout=3):
        raise RuntimeError('Локальная модель уже отвечает на другой вопрос.')
    try:
        with tempfile.TemporaryDirectory(prefix='arsenal_ai_') as temp:
            prompt_file = os.path.join(temp, 'prompt.txt')
            system_file = os.path.join(temp, 'system.txt')
            with open(prompt_file, 'w', encoding='utf-8', newline='\n') as f:
                f.write(users[-1][:5000])
            with open(system_file, 'w', encoding='utf-8', newline='\n') as f:
                f.write('\n'.join(systems)[:5000])
            threads = max(1, min(8, os.cpu_count() or 1))
            движок = _файл_движка(_CLI_ИМЯ) or ENGINE
            args = [движок, '-m', model_path, '--jinja', '--single-turn', '--no-display-prompt',
                    '--simple-io', '--no-warmup', '--no-perf', '-n', '160', '-c', '2048',
                    '-t', str(threads), '--temp', '0.3', '-f', prompt_file, '-sysf', system_file]

            # Слои модели на видеокарту: без этого движок считает на
            # процессоре, даже если собран с поддержкой видеокарты.
            слоёв = загруженность_модели_на_gpu()
            if слоёв:
                args += ['-ngl', str(слоёв)]
            env = {k: v for k, v in os.environ.items() if not k.startswith('LLAMA_ARG_')}
            try:
                run = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     timeout=timeout, cwd=os.path.dirname(движок), env=env,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except subprocess.TimeoutExpired:
                raise RuntimeError('Локальная модель не успела ответить за 150 секунд.') from None
            except OSError as exc:
                raise RuntimeError(f'Не удалось запустить локальный движок: {exc}') from None
            if run.returncode:
                detail = run.stderr.decode('utf-8', 'replace').strip().splitlines()
                last = detail[-1][:250] if detail else 'подробностей нет'
                raise RuntimeError(f'Локальный движок завершился с кодом {run.returncode}: {last}')
            answer = _clean_answer(run.stdout.decode('utf-8', 'replace'))
            if not answer:
                raise RuntimeError('Локальная модель вернула пустой ответ.')
            return answer
    finally:
        _inference_lock.release()
