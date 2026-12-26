# -*- coding: utf-8 -*-
"""
Проверка: в простое Арсенал ничего не считает и не держит в памяти.

Заказчик сказал: «убери постоянную нагрузку на систему, пусть нагрузка
идёт только когда модель используется». Локальную Qwen убрали совсем,
поэтому проверяем главное:

  * в коде программы нет ни одного места, где поднимается llama-server
    или загружается модель в память;
  * ответ на вопрос идёт в облако, а не на видеокарту;
  * окно не прогревает модель при старте и не ставит движок само;
  * «мозг» ничего не запускает через subprocess.

Запуск:  python тест/нет_нагрузки_в_фоне.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

КОРЕНЬ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
всего = 0
ошибок = 0


def проверка(название, условие, подробно=""):
    global всего, ошибок
    всего += 1
    if условие:
        print(f"OK   {название}")
    else:
        ошибок += 1
        print(f"СБОЙ {название}" + (f" - {подробно}" if подробно else ""))


def читать(имя):
    return open(os.path.join(КОРЕНЬ, имя), encoding="utf-8").read()


main = читать("main.py")
brain = читать("brain.py")
окно = читать("console_ui.py")
слух = читать("listener.py")

# --- 1. никакого локального движка в рабочем коде ---
проверка("в brain.py нет обращений к local_ai", "local_ai" not in brain)
проверка("в main.py нет обращений к local_ai", "local_ai" not in main)
проверка("в listener.py нет обращений к local_ai", "local_ai" not in слух)

# --- 2. brain не запускает процессы ---
проверка("brain.py не запускает процессов", "subprocess" not in brain)
проверка("brain.py не поднимает сервер модели",
         "llama-server" not in brain and "llama_server" not in brain)

# --- 3. окно не прогревает и не устанавливает модель ---
проверка("окно не прогревает модель при старте",
         "прогреть_сервер" not in окно)
проверка("окно не устанавливает движок само",
         "_установить_в_фоне" not in окно and "нужна_установка" not in окно)
проверка("окно не перезапускает сервер модели",
         "перезапустить_сервер" not in окно)
проверка("окно не задействует видеокарту",
         "включить_видеокарту_сам" not in окно)

# --- 4. модель одна и она облачная ---
import brain as мозг
import inspect
код_ответа = inspect.getsource(мозг._model_fallback)
проверка("ответ даёт облачный GigaChat",
         "gigachat_api.ask" in код_ответа)
проверка("локального пути в ответе нет",
         "local" not in код_ответа and "local_ai" not in код_ответа)
проверка("просьба подробнее тоже идёт в облако или источник",
         "local_ai" not in inspect.getsource(мозг.ask_llm_stream))

# --- 5. настройки не могут вернуть локальную модель ---
import config
проверка("провайдер всегда gigachat",
         config.get("ai_provider") == "gigachat", config.get("ai_provider"))
config.set_value("ai_provider", "local")
проверка("попытка включить local не срабатывает",
         config.get("ai_provider") == "gigachat", config.get("ai_provider"))
config.set_value("ai_provider", "gigachat")

# --- 6. в окне нет упоминаний, которые путают ---
проверка("в окне нет строки про резервную Qwen",
         "(резерв)" not in окно and "Qwen + GigaChat" not in окно)
проверка("в окне нет кнопки проверки Qwen", "Проверить Qwen" not in окно)
проверка("в окне нет галочки рассуждений Qwen",
         "рассуждать перед ответом" not in окно)

print(f"\nПроверок: {всего}, ошибок: {ошибок}")
sys.exit(1 if ошибок else 0)
