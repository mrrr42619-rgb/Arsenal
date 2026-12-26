# -*- coding: utf-8 -*-
"""
check_voice.py - диагностика голоса "Арсенала".
Запуск:  .venv\\Scripts\\python.exe check_voice.py
"""
import asyncio
import os
import socket
import ssl
import sys

HOST = "speech.platform.bing.com"


def step(title):
    print("\n" + "=" * 60)
    print(title)
    print("=" * 60)


step("1. Версия edge-tts")
try:
    import edge_tts
    print("edge_tts:", getattr(edge_tts, "__version__", "?"))
    if getattr(edge_tts, "__version__", "0") < "7.0":
        print("!! Старая версия. Обновите: pip install -U edge-tts")
except Exception as exc:
    print("edge-tts не установлен:", exc)
    sys.exit(1)

step("2. DNS")
try:
    ip = socket.gethostbyname(HOST)
    print(f"{HOST} -> {ip}")
except Exception as exc:
    print("DNS не резолвится:", exc)
    print("=> Смените DNS на 1.1.1.1 / 8.8.8.8")
    ip = None

step("3. TCP + TLS на 443")
if ip:
    try:
        sock = socket.create_connection((HOST, 443), timeout=10)
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(sock, server_hostname=HOST) as tls:
            print("TLS OK, шифр:", tls.cipher()[0])
    except Exception as exc:
        print("СОЕДИНЕНИЕ РЕЖЕТСЯ:", type(exc).__name__, exc)
        print("=> Это блокировка/DPI на стороне сети. Нужен прокси или VPN.")

step("4. Реальный синтез голосом Dmitry")
PROXY = os.environ.get("ARSENAL_TTS_PROXY") or None
print("прокси:", PROXY or "не задан")


async def run():
    kwargs = {"rate": "+20%"}
    if PROXY:
        kwargs["proxy"] = PROXY
    com = edge_tts.Communicate("Проверка связи. Голос Дмитрий.",
                               "ru-RU-DmitryNeural", **kwargs)
    size = 0
    async for ch in com.stream():
        if ch.get("type") == "audio" and ch.get("data"):
            size += len(ch["data"])
    return size


try:
    got = asyncio.run(run())
    if got:
        print(f"УСПЕХ: получено {got} байт аудио. Голос Dmitry работает.")
    else:
        print("Пусто: сервис ответил, но аудио не прислал.")
except Exception as exc:
    print("ОШИБКА СИНТЕЗА:", type(exc).__name__, exc)
    print("=> Основной голос недоступен, программа уйдёт на резервный SAPI.")

step("5. Голоса Windows (резерв)")
try:
    import pyttsx3
    eng = pyttsx3.init()
    for v in eng.getProperty("voices"):
        print(f"  - {v.name}")
    eng.stop()
except Exception as exc:
    print("pyttsx3 недоступен:", exc)

step("6. Офлайн-голос Silero (мужской, резерв)")
try:
    import silero_voice
    if not silero_voice.available():
        print("torch не установлен. Чтобы получить мужской офлайн-голос:")
        print("  pip install torch --index-url https://download.pytorch.org/whl/cpu")
    else:
        print("диктор:", silero_voice.SPEAKER)
        pcm, sr = silero_voice.synthesize_pcm("Проверка офлайн голоса.")
        if pcm:
            print(f"УСПЕХ: Silero дал {len(pcm)} байт. Мужской голос работает офлайн.")
        else:
            print("Silero не смог синтезировать (см. сообщения выше).")
except Exception as exc:
    print("silero_voice недоступен:", exc)

print("\nГотово.")
