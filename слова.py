# -*- coding: utf-8 -*-
"""Проверка своих слов активации: добавление, варианты, удаление.

Запуск:  python тест/слова.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config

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


снимок = {
    "custom_words": config.custom_words(),
    "wake_word": config.get("wake_word"),
    "wake_variants_off": config.get("wake_variants_off") or {},
}

try:
    # --- добавление своего слова ---
    config.set_value("custom_words", {}, notify=False)
    config.set_value("wake_variants_off", {}, notify=False)
    config.set_value("wake_word", "арсенал", notify=False)

    ок, сообщение = config.add_custom_word("гермес")
    проверка("своё слово добавляется", ок, сообщение)
    проверка("оно попало в список своих", "гермес" in config.custom_words(),
             str(list(config.custom_words())))
    проверка("варианты произношения подобраны сами",
             len(config.variants_for("гермес")) > 1,
             str(config.variants_for("гермес")))
    проверка("оно видно в общем списке слов",
             "гермес" in config.all_words(), str(config.all_words()))

    # --- удаление отдельного варианта (в том числе подобранного самой программой) ---
    было = list(config.variants_for("гермес"))
    авто = [в for в in было if в != "гермес"][0]
    ок, сообщение = config.remove_variant("гермес", авто)
    проверка("удаляется и автоматически подобранный вариант", ок, сообщение)
    проверка("он пропал из списка",
             авто not in config.variants_for("гермес"),
             str(config.variants_for("гермес")))
    проверка("остальные варианты на месте",
             len(config.variants_for("гермес")) == len(было) - 1,
             f"было {len(было)}, стало {len(config.variants_for('гермес'))}")
    проверка("ассистент больше не отзывается на убранный вариант",
             авто not in config.wake_variants() or
             config.get("wake_word") != "гермес", авто)

    ок, сообщение = config.add_variant("гермес", авто)
    проверка("убранный вариант можно вернуть", ок, сообщение)
    проверка("и он снова в списке", авто in config.variants_for("гермес"),
             str(config.variants_for("гермес")))
    config.remove_variant("гермес", авто)

    ок, сообщение = config.remove_variant("гермес", "гермес")
    проверка("само слово активации удалить нельзя", ок is False, сообщение)
    проверка("и оно осталось в списке", "гермес" in config.variants_for("гермес"))

    # вручную добавленный вариант
    config.add_variant("гермес", "гермесик")
    ок, сообщение = config.remove_variant("гермес", "гермесик")
    проверка("свой вариант тоже удаляется", ок, сообщение)

    ок, сообщение = config.remove_variant("гермес", "такого-нет")
    проверка("несуществующий вариант не удаляется", ок is False, сообщение)

    # --- удаление слова, которым сейчас пользуются ---
    config.set_wake_word("гермес")
    проверка("слово стало активным", config.get("wake_word") == "гермес",
             config.get("wake_word"))

    ок, сообщение = config.remove_custom_word("гермес")
    проверка("активное своё слово всё-таки удаляется", ок, сообщение)
    проверка("и Арсенал возвращается к «арсенал»",
             config.get("wake_word") == "арсенал", config.get("wake_word"))
    проверка("об этом сказано понятными словами",
             "арсенал" in сообщение.lower(), сообщение)
    проверка("слова больше нет в списке своих",
             "гермес" not in config.custom_words(),
             str(list(config.custom_words())))
    проверка("и нет в общем списке",
             "гермес" not in config.all_words(), str(config.all_words()))

    # --- встроенное слово удалить нельзя ---
    ок, сообщение = config.remove_custom_word("арсенал")
    проверка("встроенное слово удалить нельзя", ок is False, сообщение)
    проверка("и оно осталось активным",
             config.get("wake_word") == "арсенал", config.get("wake_word"))

    # --- удаление неактивного своего слова ---
    config.add_custom_word("гермес")
    config.add_custom_word("орион")
    config.set_wake_word("орион")
    ок, сообщение = config.remove_custom_word("гермес")
    проверка("неактивное своё слово удаляется", ок, сообщение)
    проверка("активное при этом не меняется",
             config.get("wake_word") == "орион", config.get("wake_word"))

    # --- звёздочка из списка не мешает удалению ---
    варианты = config.custom_words().get("орион", [])
    if варианты:
        строка_как_в_окне = f" {варианты[0]} *"
        очищено = строка_как_в_окне.strip()
        if очищено.endswith("*"):
            очищено = очищено[:-1].strip()
        ок, сообщение = config.remove_variant("орион", очищено)
        проверка("вариант удаляется и со значком «*» в списке окна", ок,
                 сообщение)

    # --- после удаления слова целиком убранные варианты не остаются мусором ---
    config.add_custom_word("орион")
    авто2 = [в for в in config.variants_for("орион") if в != "орион"][0]
    config.remove_variant("орион", авто2)
    config.remove_custom_word("орион")
    проверка("после удаления слова его убранные варианты тоже стёрты",
             "орион" not in (config.get("wake_variants_off") or {}),
             str(config.get("wake_variants_off")))

finally:
    config.set_value("custom_words", снимок["custom_words"], notify=False)
    config.set_value("wake_word", снимок["wake_word"], notify=False)
    config.set_value("wake_variants_off", снимок["wake_variants_off"],
                     notify=False)

print()
print(f"Проверок: {всего}, ошибок: {ошибок}")
sys.exit(1 if ошибок else 0)
