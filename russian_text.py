# -*- coding: utf-8 -*-
"""
russian_text.py - подготовка русского текста к синтезу речи.

Зачем: нейросетевой синтез плохо читает цифры и иногда путает ударения.
Модуль превращает "1 секунду" -> "одну секунду", "10 секунд" -> "десять секунд",
"21:45" -> "двадцать один час сорок пять минут" и расставляет ударения
в словах-омографах ("замок", "уже", "потом").

Полностью офлайн, без сторонних библиотек.
"""

import re
import datetime

# ============================ ЧИСЛИТЕЛЬНЫЕ ============================

_ONES_M = ("", "один", "два", "три", "четыре", "пять", "шесть", "семь",
           "восемь", "девять")
_ONES_F = ("", "одна", "две", "три", "четыре", "пять", "шесть", "семь",
           "восемь", "девять")
_ONES_N = ("", "одно", "два", "три", "четыре", "пять", "шесть", "семь",
           "восемь", "девять")
_TEENS = ("десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
          "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать",
          "девятнадцать")
_TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят",
         "семьдесят", "восемьдесят", "девяносто")
_HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот",
             "шестьсот", "семьсот", "восемьсот", "девятьсот")

# разряды: (формы слова, род)
_SCALES = (
    (("", "", ""), "m"),
    (("тысяча", "тысячи", "тысяч"), "f"),
    (("миллион", "миллиона", "миллионов"), "m"),
    (("миллиард", "миллиарда", "миллиардов"), "m"),
    (("триллион", "триллиона", "триллионов"), "m"),
)


def plural(n, forms):
    """forms = (1 штука, 2 штуки, 5 штук)."""
    n = abs(int(n)) % 100
    if 11 <= n <= 19:
        return forms[2]
    n %= 10
    if n == 1:
        return forms[0]
    if 2 <= n <= 4:
        return forms[1]
    return forms[2]


def _triple_to_words(num, gender):
    """Число 1..999 словами."""
    words = []
    hundreds, rest = divmod(num, 100)
    if hundreds:
        words.append(_HUNDREDS[hundreds])
    if 10 <= rest <= 19:
        words.append(_TEENS[rest - 10])
    else:
        tens, ones = divmod(rest, 10)
        if tens:
            words.append(_TENS[tens])
        if ones:
            table = {"f": _ONES_F, "n": _ONES_N}.get(gender, _ONES_M)
            words.append(table[ones])
    return words


def number_to_words(number, gender="m", case="nom"):
    """Целое число словами с учётом рода и винительного падежа."""
    number = int(number)
    if number == 0:
        return "ноль"
    parts = []
    if number < 0:
        parts.append("минус")
        number = -number

    groups = []
    while number > 0:
        number, rest = divmod(number, 1000)
        groups.append(rest)

    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if not group:
            continue
        forms, scale_gender = _SCALES[index] if index < len(_SCALES) else _SCALES[-1]
        # род последней группы задаёт существительное, у тысяч он женский
        group_gender = gender if index == 0 else scale_gender
        # "одна тысяча" звучит канцелярски - говорим просто "тысяча"
        if index == 1 and group == 1:
            pass
        else:
            parts.extend(_triple_to_words(group, group_gender))
        if index > 0:
            parts.append(plural(group, forms))

    text = " ".join(p for p in parts if p)

    # винительный падеж: "поставил таймер на одну секунду"
    if case == "acc":
        if text.endswith("одна"):
            text = text[:-4] + "одну"
        elif text.endswith("один") and gender == "f":
            text = text[:-4] + "одну"
    return text


# ============================ РОД СУЩЕСТВИТЕЛЬНЫХ ============================

# Явный словарь для частых слов ассистента - надёжнее любых эвристик.
_FEMININE = {
    "секунда", "секунды", "секунду", "секунд",
    "минута", "минуты", "минуту", "минут",
    "тысяча", "тысячи", "тысяч",
    "копейка", "копейки", "копеек",
    "страница", "страницы", "страниц",
    "песня", "песни", "песен", "папка", "папки", "папок",
    "программа", "программы", "программ",
    "задача", "задачи", "задач", "штука", "штуки", "штук",
    "буква", "буквы", "букв", "строка", "строки", "строк",
    "недели", "неделя", "недель", "неделю",
    "части", "часть", "частей", "вкладка", "вкладки", "вкладок",
}
_NEUTER = {
    "очко", "очка", "очков", "сообщение", "сообщения", "сообщений",
    "письмо", "письма", "писем", "слово", "слова", "слов",
    "приложение", "приложения", "приложений", "окно", "окна", "окон",
    "устройство", "устройства", "устройств", "число", "числа", "чисел",
}
# слова, после которых число стоит в винительном падеже
_ACC_ENDINGS = ("у", "ю")


def _detect_gender_case(word):
    """По следующему за числом слову определяем род и падеж."""
    if not word:
        return "m", "nom"
    low = word.lower().strip(".,!?;:»\"'")
    gender = "m"
    if low in _FEMININE:
        gender = "f"
    elif low in _NEUTER:
        gender = "n"
    elif low.endswith(("ка", "ца", "на", "та", "ла", "ра", "га", "ша", "ья")):
        gender = "f"
    elif low.endswith(("ние", "тие", "ство", "мя")):
        gender = "n"

    case = "nom"
    if gender == "f" and low.endswith(_ACC_ENDINGS):
        case = "acc"
    return gender, case


# ============================ ЗАМЕНЫ В ТЕКСТЕ ============================

_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?\b")
_DECIMAL_RE = re.compile(r"(-?\d+)[.,](\d+)")
_GROUPED_RE = re.compile(r"(?<=\d)[ \u00a0](?=\d{3}\b)")
_ORDINAL_RE = re.compile(r"\b(\d+)-(й|я|е|го|му|м|ю|ой|ей)\b", re.IGNORECASE)
_INT_RE = re.compile(r"(-?)(\d+)")

_ORD_M = {1: "первый", 2: "второй", 3: "третий", 4: "четвёртый", 5: "пятый",
          6: "шестой", 7: "седьмой", 8: "восьмой", 9: "девятый", 10: "десятый",
          11: "одиннадцатый", 12: "двенадцатый", 13: "тринадцатый",
          14: "четырнадцатый", 15: "пятнадцатый", 16: "шестнадцатый",
          17: "семнадцатый", 18: "восемнадцатый", 19: "девятнадцатый",
          20: "двадцатый", 30: "тридцатый", 40: "сороковой", 50: "пятидесятый",
          60: "шестидесятый", 70: "семидесятый", 80: "восьмидесятый",
          90: "девяностый", 100: "сотый"}


def _ordinal(num, suffix):
    """1-й -> первый, 2-я -> вторая."""
    num = int(num)
    base = _ORD_M.get(num)
    if base is None:
        tens = num - num % 10
        ones = num % 10
        if tens in _ORD_M and ones in _ORD_M:
            base = f"{_TENS[tens // 10]} {_ORD_M[ones]}" if tens >= 20 else _ORD_M.get(num)
        if base is None:
            return number_to_words(num)
    suffix = suffix.lower()
    if suffix == "ю":  # винительный: "2-ю вкладку" -> "вторую"
        return base[:-2] + ("ью" if base.endswith("ий") else "ую")
    if suffix in ("я", "ой", "ей"):
        return base[:-2] + ("ья" if base.endswith("ий") else "ая")
    if suffix == "е":
        return base[:-2] + ("ье" if base.endswith("ий") else "ое")
    if suffix in ("го", "му", "м"):
        return base[:-2] + ("ьего" if base.endswith("ий") else "ого")
    return base


def _replace_time(match):
    hours = int(match.group(1))
    minutes = int(match.group(2))
    seconds = match.group(3)
    out = [number_to_words(hours, "m"), plural(hours, ("час", "часа", "часов"))]
    if minutes:
        out += [number_to_words(minutes, "f"),
                plural(minutes, ("минута", "минуты", "минут"))]
    if seconds:
        sec = int(seconds)
        out += [number_to_words(sec, "f"),
                plural(sec, ("секунда", "секунды", "секунд"))]
    return " ".join(out)


def _replace_decimal(match):
    whole = int(match.group(1))
    frac_raw = match.group(2)
    frac = int(frac_raw)
    scale = {1: ("десятая", "десятых"), 2: ("сотая", "сотых"),
             3: ("тысячная", "тысячных")}.get(len(frac_raw), ("", ""))
    whole_words = number_to_words(whole, "f")
    whole_unit = plural(abs(whole), ("целая", "целых", "целых"))
    if not scale[0]:
        return f"{whole_words} {whole_unit} {number_to_words(frac, 'f')}"
    frac_unit = scale[0] if plural(frac, ("1", "2", "5")) == "1" else scale[1]
    return f"{whole_words} {whole_unit} {number_to_words(frac, 'f')} {frac_unit}"


_MONTHS_GENITIVE = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
_MONTH_NAMES = ("", "января", "февраля", "марта", "апреля", "мая", "июня",
                "июля", "августа", "сентября", "октября", "ноября", "декабря")
_ORDINAL_GENITIVE = {
    1: "первого", 2: "второго", 3: "третьего", 4: "четвёртого", 5: "пятого",
    6: "шестого", 7: "седьмого", 8: "восьмого", 9: "девятого", 10: "десятого",
    11: "одиннадцатого", 12: "двенадцатого", 13: "тринадцатого",
    14: "четырнадцатого", 15: "пятнадцатого", 16: "шестнадцатого",
    17: "семнадцатого", 18: "восемнадцатого", 19: "девятнадцатого",
    20: "двадцатого", 30: "тридцатого",
}


def _ordinal_genitive(number):
    number = int(number)
    if number in _ORDINAL_GENITIVE:
        return _ORDINAL_GENITIVE[number]
    tens, ones = divmod(number, 10)
    if tens:
        return _TENS[tens] + " " + _ORDINAL_GENITIVE[ones]
    return number_to_words(number)


def _year_genitive(year):
    """Разговорная родительная форма года: 1945 -> тысяча девятьсот сорок пятого."""
    year = int(year)
    if not 1000 <= year <= 2099:
        return None
    if year == 2000:
        return "двухтысячного"
    if 2000 < year <= 2099:
        return "две тысячи " + _ordinal_genitive(year % 100)
    millennia, rest = divmod(year, 1000)
    prefix = number_to_words(millennia, "f")
    if rest == 0:
        hundreds = millennia * 1000
        return number_to_words(hundreds // 100, "f") + "сотого" if millennia > 1 else "тысячного"
    if rest >= 100:
        hundreds, tail = divmod(rest, 100)
        hundred_words = _HUNDREDS[hundreds]
        if tail == 0:
            hundred_gen = {1: "сотого", 2: "двухсотого", 3: "трёхсотого", 4: "четырёхсотого",
                           5: "пятисотого", 6: "шестисотого", 7: "семисотого", 8: "восьмисотого",
                           9: "девятисотого"}[hundreds]
            if year < 2000 and millennia == 1:
                return "тысяча " + hundred_gen
            return prefix + " " + hundred_gen
        tail_words = _ordinal_genitive(tail)
        if year < 2000 and millennia == 1:
            return "тысяча " + hundred_words + " " + tail_words
        if year < 2000 and millennia == 1:
            return "тысяча " + hundred_words + " " + tail_words
        return prefix + " " + hundred_words + " " + tail_words
    return prefix + " " + _ordinal_genitive(rest)


def _ordinal_nominative(number):
    number = int(number)
    if number in _ORD_M:
        return _ORD_M[number]
    tens, ones = divmod(number, 10)
    if tens and ones and tens * 10 in _ORD_M and ones in _ORD_M:
        return _TENS[tens] + " " + _ORD_M[ones]
    return number_to_words(number)


def _year_nominative(year):
    year = int(year)
    if not 1000 <= year <= 2099:
        return None
    if year == 2000:
        return "двухтысячный"
    if 2000 < year <= 2099:
        return "две тысячи " + _ordinal_nominative(year % 100)
    thousands, rest = divmod(year, 1000)
    prefix = "тысяча" if thousands == 1 else number_to_words(thousands, "f")
    if rest == 0:
        if thousands == 1:
            return "тысячный"
        return prefix + " тысячный"
    if rest >= 100:
        hundreds, tail = divmod(rest, 100)
        head = prefix + " " + _HUNDREDS[hundreds]
        if not tail:
            hundred_nominative = {1: "сотый", 2: "двухсотый", 3: "трёхсотый", 4: "четырёхсотый",
                                 5: "пятисотый", 6: "шестисотый", 7: "семисотый", 8: "восьмисотый",
                                 9: "девятисотый"}[hundreds]
            return prefix + " " + hundred_nominative
        return head + " " + _ordinal_nominative(tail)
    return prefix + " " + _ordinal_nominative(rest)


def _ordinal_prepositional(number):
    genitive = _ordinal_genitive(number).split()
    last = genitive[-1]
    forms = {
        "первого": "первом", "второго": "втором", "третьего": "третьем",
        "четвёртого": "четвёртом", "пятого": "пятом", "шестого": "шестом",
        "седьмого": "седьмом", "восьмого": "восьмом", "девятого": "девятом",
        "десятого": "десятом", "одиннадцатого": "одиннадцатом",
        "двенадцатого": "двенадцатом", "тринадцатого": "тринадцатом",
        "четырнадцатого": "четырнадцатом", "пятнадцатого": "пятнадцатом",
        "шестнадцатого": "шестнадцатом", "семнадцатого": "семнадцатом",
        "восемнадцатого": "восемнадцатом", "девятнадцатого": "девятнадцатом",
        "двадцатого": "двадцатом", "тридцатого": "тридцатом",
    }
    genitive[-1] = forms.get(last, last)
    return " ".join(genitive)


def _year_prepositional(year):
    year = int(year)
    if not 1000 <= year <= 2099:
        return None
    if year == 2000:
        return "двухтысячном"
    if 2000 < year <= 2099:
        return "две тысячи " + _ordinal_prepositional(year % 100)
    thousands, rest = divmod(year, 1000)
    prefix = "тысяча" if thousands == 1 else number_to_words(thousands, "f")
    if rest == 0:
        return "тысячном" if thousands == 1 else prefix + " тысячном"
    if rest >= 100:
        hundreds, tail = divmod(rest, 100)
        hundred_forms = {1: "сотом", 2: "двухсотом", 3: "трёхсотом", 4: "четырёхсотом",
                         5: "пятисотом", 6: "шестисотом", 7: "семисотом", 8: "восьмисотом",
                         9: "девятисотом"}
        if tail == 0:
            return prefix + " " + hundred_forms[hundreds]
        return prefix + " " + _HUNDREDS[hundreds] + " " + _ordinal_prepositional(tail)
    return prefix + " " + _ordinal_prepositional(rest)


def _replace_year_with_suffix(match):
    year, suffix = match.groups()
    suffix = suffix.lower()
    if suffix == "году":
        words = _year_prepositional(year)
        ending = " году"
    elif suffix == "год":
        words = _year_nominative(year)
        ending = " год"
    else:
        words = _year_genitive(year)
        ending = " года" if suffix in ("г", "г.", "года") else " годов"
    return match.group(0) if words is None else words + ending


_YEAR_WITH_SUFFIX_RE = re.compile(r"(?<!\d)(1[7-9]\d{2}|20\d{2})\s*(года|году|год|гг?\.?)(?!\w)", re.I)


def _date_words(day, month, year=None):
    day, month = int(day), int(month)
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    if year is not None:
        year = int(year)
        try:
            datetime.date(year, month, day)
        except ValueError:
            return None
        year_words = _year_genitive(year)
        if year_words is None:
            return None
        return f"{_ordinal_genitive(day)} {_MONTH_NAMES[month]} {year_words} года"
    return f"{_ordinal_genitive(day)} {_MONTH_NAMES[month]}"


def _replace_text_date(match):
    day, month_word, year, suffix = match.groups()
    month = _MONTHS_GENITIVE[month_word.lower()]
    result = _date_words(day, month, year)
    if not result:
        return match.group(0)
    return result


def _replace_numeric_date(match):
    day, month, year = match.groups()
    result = _date_words(day, month, year)
    return result if result else match.group(0)


_TEXT_DATE_RE = re.compile(
    r"(?<!\w)(\d{1,2})\s+(" + "|".join(sorted(_MONTHS_GENITIVE, key=len, reverse=True)) +
    r")(?:\s+(\d{4})(?:\s*(года|год|г\.?))?)?(?!\w)", re.IGNORECASE)
_NUMERIC_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)")
_YEAR_RANGE_RE = re.compile(r"(?<!\d)(1[7-9]\d{2}|20\d{2})\s*[–—-]\s*(1[7-9]\d{2}|20\d{2})(?:\s*гг?\.?)?(?!\w)")


def _replace_year_range(match):
    left = _year_genitive(match.group(1))
    right = _year_genitive(match.group(2))
    if not left or not right:
        return match.group(0)
    return f"с {left} года по {right} года"


def expand_numbers(text):
    """Все числа в тексте -> словами; календарные даты склоняем по нормам русского языка."""
    if not text:
        return text
    text = _GROUPED_RE.sub("", text)          # 1 000 -> 1000
    text = _YEAR_RANGE_RE.sub(_replace_year_range, text)
    text = _NUMERIC_DATE_RE.sub(_replace_numeric_date, text)
    text = _TEXT_DATE_RE.sub(_replace_text_date, text)
    text = _YEAR_WITH_SUFFIX_RE.sub(_replace_year_with_suffix, text)
    text = _TIME_RE.sub(_replace_time, text)
    text = _ORDINAL_RE.sub(lambda m: _ordinal(m.group(1), m.group(2)), text)
    text = _DECIMAL_RE.sub(_replace_decimal, text)

    def repl(match):
        sign, digits = match.group(1), match.group(2)
        # слово, идущее сразу после числа - по нему берём род и падеж
        tail = text[match.end():].lstrip()
        next_word = re.match(r"[А-Яа-яЁё]+", tail)
        gender, case = _detect_gender_case(next_word.group(0) if next_word else "")
        value = int(digits)
        if len(digits) > 15:
            return " ".join(_ONES_M[int(d)] if d != "0" else "ноль" for d in digits)
        words = number_to_words(value, gender, case)
        return ("минус " + words) if sign == "-" else words

    return _INT_RE.sub(repl, text)


# ============================ УДАРЕНИЯ ============================

# Silero принимает знак "+" перед ударной гласной.
# Сюда добавляйте слова, которые голос читает с неверным ударением.
ACCENTS = {
    # --- формы "готов": ударение на последний слог ---
    "готов": "гот+ов",
    "готова": "гот+ова",
    "готово": "гот+ово",
    "готовы": "гот+овы",

    # --- частые омографы и слова, где синтез ошибается ---
    "связи": "св+язи",  # «на связи»: фиксируем ударение на «я»
    "звонит": "звон+ит",
    "звонишь": "звон+ишь",
    "звонят": "звон+ят",
    "включит": "включ+ит",
    "включишь": "включ+ишь",
    "включен": "включ+ён",
    "включена": "включен+а",
    "включено": "включен+о",
    "включены": "включен+ы",
    "начался": "нач+ался",
    "начались": "начал+ись",
    "красивее": "крас+ивее",
    "запущен": "зап+ущен",
    "запущена": "запущен+а",
    "запущены": "запущен+ы",
    "создан": "с+оздан",
    "создана": "создан+а",
    "занят": "з+анят",
    "занята": "занят+а",
    "понял": "п+онял",
    "поняла": "понял+а",
    "процент": "проц+ент",
    "процента": "проц+ента",
    "процентов": "проц+ентов",
    "минуты": "мин+уты",
    "минуту": "мин+уту",
    "секунды": "сек+унды",
    "секунду": "сек+унду",
    "часов": "час+ов",
    "открыт": "откр+ыт",
    "открыта": "откр+ыта",
    "закрыт": "закр+ыт",
    "найден": "н+айден",
    "найдена": "найден+а",
    "найдено": "н+айдено",
    "включаю": "включ+аю",
    "выключаю": "выключ+аю",
    # Частые исторические термины и формы с нестандартным для TTS ударением.
    "период": "пер+иод", "периода": "пер+иода", "периоде": "пер+иоде",
    "периоды": "пер+иоды", "периодом": "пер+иодом",
    "война": "войн+а", "войны": "войн+ы", "войне": "войн+е",
    "войну": "войн+у", "войной": "войн+ой", "войною": "войн+ою",
    "великой": "вел+икой", "великая": "вел+икая", "великую": "вел+икую",
    "великого": "вел+икого", "великие": "вел+икие", "великих": "вел+иких",
    "отечественная": "от+ечественная", "отечественной": "от+ечественной",
    "отечественную": "от+ечественную", "отечественного": "от+ечественного",
    "отечественные": "от+ечественные", "отечественных": "от+ечественных",
    "мировая": "миров+ая", "мировой": "миров+ой", "мировую": "миров+ую",
    "мирового": "миров+ого",
    "первая": "п+ервая", "первой": "п+ервой", "первую": "п+ервую",
    "вторая": "втор+ая", "второй": "втор+ой", "вторую": "втор+ую",
}
# служебное - убираем пустые/мусорные ключи
ACCENTS = {k: v for k, v in ACCENTS.items() if v}

_WORD_RE = re.compile(r"[А-Яа-яЁё]+")


def put_accents(text):
    if not text:
        return text

    def repl(match):
        word = match.group(0)
        fixed = ACCENTS.get(word.lower())
        if not fixed:
            return word
        # сохраняем заглавную букву
        if word[0].isupper():
            return fixed[0].upper() + fixed[1:]
        return fixed

    return _WORD_RE.sub(repl, text)


# ============================ ГЛАВНАЯ ФУНКЦИЯ ============================

_ABBR = {
    "т.е.": "то есть", "т.д.": "так далее", "т.п.": "тому подобное",
    "т.к.": "так как", "др.": "другие", "см.": "смотри",
    "г.": "года", "гг.": "годов", "руб.": "рублей", "коп.": "копеек",
    "мин.": "минут", "сек.": "секунд", "ч.": "часов",
    "кг": "килограмм", "км": "километров", "гб": "гигабайт",
    "мб": "мегабайт", "кб": "килобайт", "тб": "терабайт",
    "°c": " градусов цельсия", "°с": " градусов цельсия",
}


_RANGE_RE = re.compile(r"\b(\d+)\s+до\s+(\d+)\b")

_GEN = {"один": "одного", "одна": "одной", "два": "двух", "две": "двух",
        "три": "трёх", "четыре": "четырёх", "пять": "пяти", "шесть": "шести",
        "семь": "семи", "восемь": "восьми", "девять": "девяти",
        "десять": "десяти", "сорок": "сорока", "сто": "ста"}


def _to_genitive(words):
    """"от десяти до пятнадцати" - последнее слово в родительный падеж."""
    parts = words.split()
    if not parts:
        return words
    last = parts[-1]
    if last in _GEN:
        parts[-1] = _GEN[last]
    elif last.endswith("ь"):
        parts[-1] = last[:-1] + "и"          # пятнадцать -> пятнадцати
    elif last.endswith("о"):
        parts[-1] = last[:-1] + "а"          # девяносто -> девяноста
    return " ".join(parts)


def _expand_range(match):
    left = _to_genitive(number_to_words(int(match.group(1))))
    right = _to_genitive(number_to_words(int(match.group(2))))
    return f"от {left} до {right}"


def normalize(text):
    """Полная подготовка текста к синтезу."""
    if text is None:
        return ""
    out = str(text)
    # Сначала превращаем интервалы лет, пока сокращение «гг.» не раскрыто
    # общим словарём сокращений (иначе потеряется его связь с датой).
    out = _YEAR_RANGE_RE.sub(_replace_year_range, out)
    out = _RANGE_RE.sub(_expand_range, out)
    low = out.lower()
    for abbr, full in _ABBR.items():
        if abbr in low:
            out = re.sub(re.escape(abbr), full, out, flags=re.IGNORECASE)
            low = out.lower()
    out = expand_numbers(out)
    out = put_accents(out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


if __name__ == "__main__":
    tests = [
        "Поставил таймер на 10 секунд, сэр.",
        "До окончания таймера осталось 1 секунду, сэр.",
        "Осталось 2 минуты и 21 секунда.",
        "Сейчас 21:45, температура -5 градусов.",
        "Найдено 1234 файла, всего 15.5 гб.",
        "Открываю 2-ю вкладку, страница 3-я.",
        "Индексатор загрузил кэш: 689 приложений.",
        "1 час, 2 часа, 5 часов, 21 час.",
    ]
    for t in tests:
        print(f"{t}\n  -> {normalize(t)}\n")
