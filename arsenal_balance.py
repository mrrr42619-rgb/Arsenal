"""Остаток по модели. Учёт из ответов Арсенала не является балансом аккаунта."""
import json
import socket
import http.client
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import gigachat_api as api

URL = "https://api.giga.chat/v1/balance"
# Russian Trusted Root CA. Только для запросов этого модуля.
# https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt
_ROOT_CA = """-----BEGIN CERTIFICATE-----
MIIFwjCCA6qgAwIBAgICEAAwDQYJKoZIhvcNAQELBQAwcDELMAkGA1UEBhMCUlUx
PzA9BgNVBAoMNlRoZSBNaW5pc3RyeSBvZiBEaWdpdGFsIERldmVsb3BtZW50IGFu
ZCBDb21tdW5pY2F0aW9uczEgMB4GA1UEAwwXUnVzc2lhbiBUcnVzdGVkIFJvb3Qg
Q0EwHhcNMjIwMzAxMjEwNDE1WhcNMzIwMjI3MjEwNDE1WjBwMQswCQYDVQQGEwJS
VTE/MD0GA1UECgw2VGhlIE1pbmlzdHJ5IG9mIERpZ2l0YWwgRGV2ZWxvcG1lbnQg
YW5kIENvbW11bmljYXRpb25zMSAwHgYDVQQDDBdSdXNzaWFuIFRydXN0ZWQgUm9v
dCBDQTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBAMfFOZ8pUAL3+r2n
qqE0Zp52selXsKGFYoG0GM5bwz1bSFtCt+AZQMhkWQheI3poZAToYJu69pHLKS6Q
XBiwBC1cvzYmUYKMYZC7jE5YhEU2bSL0mX7NaMxMDmH2/NwuOVRj8OImVa5s1F4U
zn4Kv3PFlDBjjSjXKVY9kmjUBsXQrIHeaqmUIsPIlNWUnimXS0I0abExqkbdrXbX
YwCOXhOO2pDUx3ckmJlCMUGacUTnylyQW2VsJIyIGA8V0xzdaeUXg0VZ6ZmNUr5Y
Ber/EAOLPb8NYpsAhJe2mXjMB/J9HNsoFMBFJ0lLOT/+dQvjbdRZoOT8eqJpWnVD
U+QL/qEZnz57N88OWM3rabJkRNdU/Z7x5SFIM9FrqtN8xewsiBWBI0K6XFuOBOTD
4V08o4TzJ8+Ccq5XlCUW2L48pZNCYuBDfBh7FxkB7qDgGDiaftEkZZfApRg2E+M9
G8wkNKTPLDc4wH0FDTijhgxR3Y4PiS1HL2Zhw7bD3CbslmEGgfnnZojNkJtcLeBH
BLa52/dSwNU4WWLubaYSiAmA9IUMX1/RpfpxOxd4Ykmhz97oFbUaDJFipIggx5sX
ePAlkTdWnv+RWBxlJwMQ25oEHmRguNYf4Zr/Rxr9cS93Y+mdXIZaBEE0KS2iLRqa
OiWBki9IMQU4phqPOBAaG7A+eP8PAgMBAAGjZjBkMB0GA1UdDgQWBBTh0YHlzlpf
BKrS6badZrHF+qwshzAfBgNVHSMEGDAWgBTh0YHlzlpfBKrS6badZrHF+qwshzAS
BgNVHRMBAf8ECDAGAQH/AgEEMA4GA1UdDwEB/wQEAwIBhjANBgkqhkiG9w0BAQsF
AAOCAgEAALIY1wkilt/urfEVM5vKzr6utOeDWCUczmWX/RX4ljpRdgF+5fAIS4vH
tmXkqpSCOVeWUrJV9QvZn6L227ZwuE15cWi8DCDal3Ue90WgAJJZMfTshN4OI8cq
W9E4EG9wglbEtMnObHlms8F3CHmrw3k6KmUkWGoa+/ENmcVl68u/cMRl1JbW2bM+
/3A+SAg2c6iPDlehczKx2oa95QW0SkPPWGuNA/CE8CpyANIhu9XFrj3RQ3EqeRcS
AQQod1RNuHpfETLU/A2gMmvn/w/sx7TB3W5BPs6rprOA37tutPq9u6FTZOcG1Oqj
C/B7yTqgI7rbyvox7DEXoX7rIiEqyNNUguTk/u3SZ4VXE2kmxdmSh3TQvybfbnXV
4JbCZVaqiZraqc7oZMnRoWrXRG3ztbnbes/9qhRGI7PqXqeKJBztxRTEVj8ONs1d
WN5szTwaPIvhkhO3CO5ErU2rVdUr89wKpNXbBODFKRtgxUT70YpmJ46VVaqdAhOZ
D9EUUn4YaeLaS8AjSF/h7UkjOibNc4qVDiPP+rkehFWM66PVnP1Msh93tc+taIfC
EYVMxjh8zNbFuoc7fzvvrFILLe7ifvEIUqSVIC/AzplM/Jxw7buXFeGP1qVCBEHq
391d/9RAfaZ12zkwFsl+IKwE/OZxW8AHa9i1p4GO0YSNuczzEm4=
-----END CERTIFICATE-----
"""
_guard = threading.Lock()
_snapshot = None


def spent_total():
    """Повреждённая локальная статистика не мешает запросу остатка."""
    try:
        value = api.usage_report()["spent"]
    except (AttributeError, TypeError, ValueError, KeyError, OverflowError):
        return None
    return value if type(value) is int and value >= 0 else None


_started = spent_total()


def _family(value):
    name = re.sub(r"[\s_:.-]", "", str(value).lower())
    name = re.sub(r"tokens?$", "", name)
    match = re.fullmatch(r"gigachat(?:2)?(lite|pro|max)?", name)
    return (match[1] or "lite") if match else name


def remaining(data, model):
    """Без однозначной строки выбранной модели остаток неизвестен."""
    rows = data.get("balance") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not model:
        return None
    matches = [r for r in rows if isinstance(r, dict)
               and _family(r.get("usage", "")) == _family(model)]
    if len(matches) != 1:
        return None
    amount = matches[0].get("value")
    if type(amount) is float and amount.is_integer():
        amount = int(amount)
    if isinstance(amount, str) and re.fullmatch("[0-9]{1,18}", amount):
        amount = int(amount)
    return amount if type(amount) is int and amount >= 0 else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _context():
    context = ssl.create_default_context()
    context.load_verify_locations(cadata=_ROOT_CA)
    return context


class _BalanceError(Exception):
    """Только подготовленное сообщение, без данных запроса и ответа."""


def _explain(stage, error):
    cause = getattr(error, "reason", error) if isinstance(error, urllib.error.URLError) else error
    if isinstance(error, urllib.error.HTTPError):
        code = error.code
        if code == 403 and stage == "Баланс":
            return "Баланс недоступен для этого доступа (HTTP 403). Проверьте пакет токенов в кабинете GigaChat."
        detail = {401:"проверьте авторизацию", 403:"проверьте ключ и тип доступа",
                  429:"слишком много запросов"}.get(code, "ошибка сервера")
        return f"{stage} — HTTP {code}, {detail}."
    if isinstance(cause, ssl.SSLCertVerificationError):
        code = getattr(cause, "verify_code", None)
        return f"{stage} — сертификат не прошёл проверку" + (f" (код {code})." if code else ".")
    if isinstance(cause, ssl.SSLError):
        return f"{stage} — ошибка защищённого соединения TLS."
    if isinstance(cause, socket.gaierror):
        return f"{stage} — не удалось найти адрес сервера (DNS)."
    if isinstance(cause, (TimeoutError, socket.timeout)):
        return f"{stage} — сервер не ответил вовремя."
    if isinstance(cause, ConnectionRefusedError):
        return f"{stage} — сервер отклонил соединение."
    if isinstance(cause, (ValueError, KeyError, TypeError)):
        return f"{stage} — неожиданный формат ответа."
    return f"{stage} — соединение недоступно."


def _fetch(opener, request, stage):
    try:
        with opener.open(request, timeout=8) as response:
            return json.load(response)
    except (OSError, ValueError, http.client.HTTPException) as error:
        if isinstance(error, urllib.error.HTTPError):
            error.close()
        raise _BalanceError(_explain(stage, error)) from None


def _request():
    opener = urllib.request.build_opener(_NoRedirect(),
        urllib.request.HTTPSHandler(context=_context()))
    token = api._token if api._token_expires > time.time() + 10 else None
    if not token:
        body = urllib.parse.urlencode({"scope": api.SCOPE}).encode()
        req = urllib.request.Request(api.OAUTH_URL, data=body, headers={
            "RqUID": str(uuid.uuid4()), "Authorization": "Basic " + api.AUTH_KEY,
            "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
        auth = _fetch(opener, req, "Авторизация")
        token = auth.get("access_token") if isinstance(auth, dict) else None
    if not isinstance(token, str) or not token:
        raise _BalanceError("Авторизация — сервер не вернул токен доступа.")
    request = urllib.request.Request(URL, headers={
        "Authorization": "Bearer " + token, "Accept": "application/json"})
    return remaining(_fetch(opener, request, "Баланс"), api.MODEL)


def read(force=False):
    """Один запрос на несколько обращений, без фонового опроса в простое."""
    global _snapshot
    with _guard:
        spent = spent_total()
        if _snapshot and _snapshot[:2] == (api.MODEL, spent):
            age = time.monotonic() - _snapshot[2]
            if age < (3 if force else 60) and not (force and _snapshot[3] is None):
                return _snapshot[3:]
        amount, note = None, ""
        try:
            if api.AUTH_KEY:
                amount = _request()
                if amount is None:
                    note = "Для этой модели нет однозначного остатка."
            else:
                note = "Нет ключа GigaChat."
        except _BalanceError as error:
            note = str(error)
        except (OSError, ValueError, KeyError, TypeError) as error:
            note = _explain("Баланс", error)
        _snapshot = (api.MODEL, spent, time.monotonic(), amount, note)
        return amount, note


def label(amount, spent):
    if amount is None:
        if spent is None or _started is None:
            return "GigaChat  ·  баланс недоступен"
        return f"GigaChat  ·  за запуск {max(0, spent - _started):,} ток.".replace(",", " ")
    return f"GigaChat  ·  осталось {amount:,} ток.".replace(",", " ")


def voice():
    amount, note = read(force=True)
    if amount is not None:
        return f"По данным GigaChat осталось {amount} токенов."
    current = spent_total()
    if current is None or _started is None:
        return "Не удалось получить остаток и расход GigaChat."
    spent = max(0, current - _started)
    return f"Остаток GigaChat неизвестен. За этот запуск учтено {spent} токенов."
