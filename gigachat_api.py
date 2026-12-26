# -*- coding: utf-8 -*-
"""
gigachat_api.py - подключение российской нейросети GigaChat (Сбер).

Зачем: Groq и OpenAI блокируют доступ из России (ошибка Forbidden).
GigaChat работает БЕЗ VPN и даёт физлицам 1 000 000 токенов бесплатно.

Ключ берётся из gigachat_key.txt или переменной GIGACHAT_KEY.
Библиотек не требует - только стандартный Python.

Как работает авторизация:
  1. Authorization Key (из личного кабинета) обменивается на access-токен
  2. Токен живёт 30 минут, потом обновляется автоматически
"""

import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

_HERE = os.path.dirname(os.path.abspath(__file__))

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"

SCOPE = os.environ.get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
MODEL = os.environ.get("GIGACHAT_MODEL", "GigaChat")

# Сертификат Минцифры может отсутствовать в системе - тогда проверку
# отключаем (запрос идёт к официальному домену Сбера).
VERIFY_SSL = os.environ.get("GIGACHAT_VERIFY_SSL", "0") not in ("", "0", "no")

_token = None
_token_expires = 0.0
_lock = threading.Lock()
_disabled = False

# Учёт расхода токенов: сохраняем между запусками
USAGE_FILE = os.path.join(_HERE, "gigachat_usage.json")
FREE_LIMIT = 900_000          # столько даётся на GigaChat 2 Lite на 12 месяцев
_usage = {"total_tokens": 0, "requests": 0, "since": ""}
_quota_exhausted = False


def _load_usage():
    try:
        with open(USAGE_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            _usage.update(data)
    except Exception:
        pass
    if not _usage.get("since"):
        _usage["since"] = time.strftime("%Y-%m-%d")


def _save_usage():
    try:
        with open(USAGE_FILE, "w", encoding="utf-8") as handle:
            json.dump(_usage, handle, ensure_ascii=False)
    except Exception:
        pass


def _count_usage(data):
    """Складываем токены из ответа модели."""
    try:
        used = int((data.get("usage") or {}).get("total_tokens") or 0)
    except Exception:
        used = 0
    if used <= 0:
        return
    _usage["total_tokens"] = int(_usage.get("total_tokens", 0)) + used
    _usage["requests"] = int(_usage.get("requests", 0)) + 1
    # сохраняем не каждый раз, чтобы не дёргать диск
    if _usage["requests"] % 5 == 0:
        _save_usage()


def usage_report():
    """Сколько израсходовано (по нашему счётчику)."""
    spent = int(_usage.get("total_tokens", 0))
    left = max(0, FREE_LIMIT - spent)
    return {
        "spent": spent,
        "left": left,
        "requests": int(_usage.get("requests", 0)),
        "since": _usage.get("since", ""),
        "percent": round(spent * 100.0 / FREE_LIMIT, 1) if FREE_LIMIT else 0.0,
    }


_load_usage()


# ============================================================
#  КЛЮЧ ВСТАВЛЕН ПРЯМО СЮДА - отдельный файл не нужен.
#  Если понадобится заменить: developers.sber.ru/studio ->
#  проект -> Настройки API -> Сгенерировать Authorization Key
#  и вписать новую строку между кавычками ниже.
# ============================================================

BUILTIN_KEY = ""


def _read_key():
    """Приоритет: переменная окружения -> файл gigachat_key.txt -> ключ в коде."""
    key = os.environ.get("GIGACHAT_KEY", "").strip()
    if key:
        return key
    path = os.path.join(_HERE, "gigachat_key.txt")
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "ВСТАВЬТЕ" in line.upper():
                    continue
                return line
    except Exception:
        pass
    return BUILTIN_KEY.strip()


AUTH_KEY = _read_key()


def available():
    return bool(AUTH_KEY) and not _disabled and not _quota_exhausted


def _ssl_context():
    if VERIFY_SSL:
        return ssl.create_default_context()
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _post(url, data, headers, timeout=15):
    body = data.encode("utf-8") if isinstance(data, str) else data
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout,
                                context=_ssl_context()) as response:
        return json.loads(response.read().decode("utf-8"))


def _refresh_token():
    """Меняем Authorization Key на access-токен (живёт 30 минут)."""
    global _token, _token_expires, _disabled
    payload = urllib.parse.urlencode({"scope": SCOPE})
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "RqUID": str(uuid.uuid4()),
        "Authorization": f"Basic {AUTH_KEY}",
    }
    try:
        data = _post(OAUTH_URL, payload, headers, timeout=15)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "ignore")[:200]
        except Exception:
            pass
        if exc.code in (401, 403):
            _disabled = True
            print(f"[Мозг] GigaChat отклонил ключ ({exc.code}). "
                  f"Проверьте Authorization Key и scope. {detail}")
        else:
            print(f"[Мозг] GigaChat: ошибка авторизации {exc.code}. {detail}")
        return False
    except Exception as exc:
        print(f"[Мозг] GigaChat недоступен: {exc}")
        return False

    token = data.get("access_token")
    if not token:
        return False
    _token = token
    # expires_at приходит в миллисекундах; минута запаса
    expires_at = data.get("expires_at")
    if expires_at:
        _token_expires = float(expires_at) / 1000.0 - 60
    else:
        _token_expires = time.time() + 25 * 60
    return True


def _ensure_token():
    with _lock:
        if _token and time.time() < _token_expires:
            return _token
        if _refresh_token():
            return _token
        return None


def _предел_ответа(messages, задано=None):
    """
    Сколько токенов разрешить в ответе.

    Раньше жёстко стояло 180 - это примерно полтора предложения, и ответ
    обрывался. Обычный ответ - 30-50 слов (с запасом 420 токенов),
    подробный («расскажи подробнее») около 85 слов - до 700.
    """
    if задано:
        return int(задано)
    тексты = " ".join(str(сообщение.get("content", ""))
                      for сообщение in (messages or [])).lower()
    if ("около 85 слов" in тексты or "пять-шесть предложений" in тексты
            or "раскрой ответ подробнее" in тексты):
        return 700
    return 420


def ask(messages, temperature=0.15, max_tokens=None, timeout=20):
    """messages - список {'role':..., 'content':...}. Возвращает текст или None."""
    if not available():
        return None
    token = _ensure_token()
    if not token:
        return None

    payload = json.dumps({
        "model": MODEL,
        "messages": messages,
        "temperature": max(0.01, temperature),
        "max_tokens": _предел_ответа(messages, max_tokens),
        "stream": False,
    }, ensure_ascii=False)

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "RqUID": str(uuid.uuid4()),
    }
    try:
        data = _post(CHAT_URL, payload, headers, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            # токен протух раньше времени - обновляем и пробуем ещё раз
            with _lock:
                globals()["_token_expires"] = 0.0
            token = _ensure_token()
            if not token:
                return None
            headers["Authorization"] = f"Bearer {token}"
            try:
                data = _post(CHAT_URL, payload, headers, timeout=timeout)
            except Exception:
                return None
        elif exc.code in (402, 429):
            # 402 - закончились токены, 429 - превышен лимит частоты
            global _quota_exhausted
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "ignore")[:160]
            except Exception:
                pass
            if exc.code == 402 or "quota" in detail.lower() or "token" in detail.lower():
                _quota_exhausted = True
                _save_usage()
                print("[Мозг] Токены GigaChat закончились. "
                      "Перехожу на Википедию - ассистент продолжит работать. "
                      "Как пополнить: см. ТОКЕНЫ_ЗАКОНЧИЛИСЬ.md")
            else:
                print("[Мозг] GigaChat: слишком часто, пропускаю запрос.")
            return None
        else:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "ignore")[:160]
            except Exception:
                pass
            print(f"[Мозг] GigaChat ошибка {exc.code}: {detail}")
            return None
    except Exception as exc:
        print(f"[Мозг] GigaChat не ответил: {exc}")
        return None

    _count_usage(data)
    try:
        return (data["choices"][0]["message"]["content"] or "").strip()
    except Exception:
        return None


def check():
    """Диагностика подключения."""
    if not AUTH_KEY:
        print("Ключ GigaChat не найден. Вставьте его в gigachat_key.txt")
        return False
    print(f"Ключ найден: {AUTH_KEY[:10]}... | scope: {SCOPE} | модель: {MODEL}")
    token = _ensure_token()
    if not token:
        print("Не удалось получить access-токен.")
        return False
    print("Авторизация успешна.")
    answer = ask([
        {"role": "system", "content": "Отвечай одним коротким предложением."},
        {"role": "user", "content": "Скажи, что связь работает."},
    ])
    print("Ответ модели:", answer)
    report = usage_report()
    print(f"\nРасход токенов: {report['spent']} из {FREE_LIMIT} "
          f"({report['percent']}%), осталось ~{report['left']}")
    print(f"Запросов сделано: {report['requests']}, учёт с {report['since']}")
    return bool(answer)


if __name__ == "__main__":
    check()
