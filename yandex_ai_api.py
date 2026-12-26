# -*- coding: utf-8 -*-
"""Yandex AI Studio для Арсенала: API-ключ и ID каталога в отдельных файлах.
Версия 2026-08-23. Модель Alice AI LLM через API, не приложение Алиса.
"""
import json
import os
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = 'https://ai.api.cloud.yandex.net/v1/responses'
MODEL = os.environ.get('YANDEX_AI_MODEL', 'aliceai-llm')


def _value(env, filename):
    value = os.environ.get(env, '').strip()
    if value:
        return value
    try:
        with open(os.path.join(HERE, filename), encoding='utf-8-sig') as f:
            return next((x.strip() for x in f if x.strip() and not x.lstrip().startswith('#')), '')
    except OSError:
        return ''


def _credentials():
    return _value('YANDEX_AI_API_KEY', 'yandex_ai_key.txt'), _value('YANDEX_FOLDER_ID', 'yandex_folder_id.txt')


def available():
    return all(_credentials())


def ask(messages, temperature=0.15, max_tokens=180, timeout=20):
    key, folder = _credentials()
    if not key:
        raise RuntimeError('Нет API-ключа: создайте yandex_ai_key.txt рядом с программой.')
    if not folder:
        raise RuntimeError('Нет ID каталога: создайте yandex_folder_id.txt рядом с программой.')
    payload = json.dumps({'model': f'gpt://{folder}/{MODEL}', 'temperature': temperature,
                          'max_output_tokens': max_tokens, 'input': messages},
                         ensure_ascii=False).encode('utf-8')
    request = urllib.request.Request(URL, data=payload, method='POST', headers={
        'Content-Type': 'application/json', 'Authorization': 'Api-Key ' + key})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        why = {400: 'проверьте ID каталога и модель', 401: 'ключ отклонён',
               403: 'нет доступа: проверьте права и платёжный аккаунт',
               404: 'модель или каталог не найдены', 429: 'превышен лимит запросов'}.get(exc.code, 'ошибка сервиса')
        raise RuntimeError(f'Яндекс: HTTP {exc.code}, {why}.') from None
    except (OSError, urllib.error.URLError) as exc:
        raise RuntimeError(f'Яндекс недоступен: {type(exc).__name__}. Проверьте интернет и доступность сервиса.') from None
    answer = ''
    for item in data.get('output', []):
        if item.get('type') == 'message':
            for part in item.get('content', []):
                if part.get('type') == 'output_text' and isinstance(part.get('text'), str):
                    answer += part['text']
    answer = answer.strip()
    if not answer:
        raise RuntimeError('Яндекс вернул пустой или непонятный ответ.')
    return answer


def check():
    try:
        print('Проверка Яндекса (может расходовать платные токены)...')
        print('Ответ:', ask([{'role': 'user', 'content': 'Ответь коротко: связь работает?'}]))
        return True
    except Exception as exc:
        print('Проверка не удалась:', exc)
        return False


if __name__ == '__main__':
    check()
