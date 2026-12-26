# -*- coding: utf-8 -*-
"""
Убирает из журнала Арсенала технические надписи вида «[Команды] Отправил
Windows команду открытия диспетчера задач.».

Надписи печатает main.py (функции обработки действий Windows). Скрипт правит
его на месте: подробности остаются в коде, но выводятся только при включённом
подробном режиме (переменная окружения ARSENAL_VERBOSE=1).

Запуск:  python УБРАТЬ_ЛИШНИЕ_НАДПИСИ.py
Файл ищется рядом со скриптом и на уровень выше.
"""

import os
import re
import shutil
import sys

ОБРАЗЕЦ = re.compile(r'^(\s*)print\("\[Команды\] " \+ message\)\s*$')


def найти_main():
    здесь = os.path.dirname(os.path.abspath(__file__))
    for папка in (здесь, os.path.dirname(здесь)):
        путь = os.path.join(папка, "main.py")
        if os.path.isfile(путь):
            return путь
    return ""


def почистить(путь):
    исходник = open(путь, encoding="utf-8").read()
    if "ПОДРОБНО" in исходник:
        print("Уже почищено: надписей «[Команды]» в журнале нет.")
        return True
    строки = исходник.split("\n")
    заменено = 0
    for номер, строка in enumerate(строки):
        совпадение = ОБРАЗЕЦ.match(строка)
        if not совпадение:
            continue
        отступ = совпадение.group(1)
        строки[номер] = (отступ + 'if getattr(indexer, "ПОДРОБНО", False):\n'
                         + отступ + '    print("[Команды] " + message)')
        заменено += 1
    if not заменено:
        print("Строк «[Команды]» не нашёл: похоже, main.py другой версии.")
        return False
    новый = "\n".join(строки)
    try:
        compile(новый, путь, "exec")
    except SyntaxError as сбой:
        print(f"Не рискую: после правки код не собирается ({сбой}). Файл не изменён.")
        return False
    shutil.copy2(путь, путь + ".до_правки")
    with open(путь, "w", encoding="utf-8", newline="\n") as файл:
        файл.write(новый)
    print(f"Готово: убрано надписей - {заменено}. Копия старого файла: main.py.до_правки")
    return True


def main():
    путь = найти_main()
    if not путь:
        print("Не нашёл main.py рядом со скриптом. Положите скрипт в папку программы.")
        return 1
    print("Правлю: " + путь)
    return 0 if почистить(путь) else 1


if __name__ == "__main__":
    sys.exit(main())
