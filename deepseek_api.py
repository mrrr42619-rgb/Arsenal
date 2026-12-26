# -*- coding: utf-8 -*-
"""DeepSeek для Арсенала. Ключ: deepseek_key.txt или DEEPSEEK_API_KEY.
Версия 2026-08-23. Только стандартная библиотека, HTTPS без прокси.
"""
import json
import os
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = 'https://api.deepseek.com/chat/completions'
MODEL = os.environ.get('DEEPSEEK_MODEL', 'deepseek-v4-flash')


def _key():
    key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if key:
        return key
    try:
        with open(os.path.join(HERE, 'deepseek_key.txt'), encoding='utf-8-sig') as f:
            return next((x.strip() for x in f if x.strip() and not x.lstrip().startswith('#')), '')
    except OSError:
        return ''


def available():
    return bool(_key())


def ask(messages, temperature=0.15, max_tokens=180, timeout=20):
    key = _key()
    if not key:
        raise RuntimeError('Нет ключа: создайте deepseek_key.txt рядом с программой.')
    payload = json.dumps({'model': MODEL, 'messages': messages, 'temperature': temperature,
                          'max_tokens': max_tokens, 'thinking': {'type': 'disabled'}, 'stream': False}, ensure_ascii=False).encode('utf-8')
    request = urllib.request.Request(URL, data=payload, method='POST', headers={
        'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
    try:
        # Не используем ни системный прокси, ни прокси из переменных среды.
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        why = {401: 'ключ отклонён', 402: 'проверьте баланс', 403: 'доступ запрещён',
               429: 'превышен лимит запросов'}.get(exc.code, 'ошибка сервиса')
        raise RuntimeError(f'DeepSeek: HTTP {exc.code}, {why}.') from None
    except (OSError, urllib.error.URLError) as exc:
        raise RuntimeError(f'DeepSeek недоступен: {type(exc).__name__}. Проверьте интернет и доступность сервиса.') from None
    try:
        answer = data['choices'][0]['message']['content'].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        answer = ''
    if not answer:
        raise RuntimeError('DeepSeek вернул пустой или непонятный ответ.')
    return answer


def check():
    try:
        print('Проверка DeepSeek (может расходовать платные токены)...')
        print('Ответ:', ask([{'role': 'user', 'content': 'Ответь коротко: связь работает?'}]))
        return True
    except Exception as exc:
        print('Проверка не удалась:', exc)
        return False


if __name__ == '__main__':
    check()
