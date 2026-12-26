# -*- coding: utf-8 -*-
"""Регрессия: релевантные факты, полные предложения и годовые оговорки."""
import json
import re
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brain
import listener
import russian_text


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self, _limit):
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


DIPLODOCUS_FULL_ARTICLE = """Диплодок — род динозавров.

== Внешний вид ==
Это краткое вводное предложение.

== Описание ==
По подсчётам 1991 года диплодок мог достигать 54 метров. Подобные оценки оказались неверными.
Диплодок в среднем достигал длины 27 метров, а самые крупные особи могли достигать 35 метров.
Из них большая часть приходилась на шею и хвост.
Голова была мала в сравнении с размерами животного.

== Питание ==
Диплодок питался растениями.
"""


class TestCompleteRelevantAnswers(unittest.TestCase):
    def setUp(self):
        brain._cache.clear()

    def test_appearance_uses_full_relevant_article_not_intro(self):
        payload = {"query": {"pages": [{
            "pageid": 55, "ns": 0, "title": "Диплодок",
            "extract": DIPLODOCUS_FULL_ARTICLE,
        }]}}
        with patch.object(brain.urllib.request, "urlopen", return_value=_Response(payload)) as open_url, \
             patch.object(brain, "_model_fallback", side_effect=AssertionError("не должно вызываться")):
            answer = brain._verified_reply("как выглядел диплодок")
        self.assertIn("27 метров", answer)
        self.assertIn("шею и хвост", answer)
        self.assertIn("Голова была мала", answer)
        self.assertNotIn("54 метров", answer)
        self.assertNotIn("500 млн", answer)
        self.assertNotIn("краткое вводное", answer)
        self.assertNotIn("неполным", answer)
        request_url = open_url.call_args.args[0].full_url
        self.assertNotIn("exintro", request_url)

    def test_appearance_does_not_treat_irrelevant_article_as_verified(self):
        payload = {"query": {"pages": [{
            "pageid": 55, "ns": 0, "title": "Диплодок",
            "extract": "Диплодок жил в юрском периоде. В статье нет описания его внешности.",
        }]}}
        with patch.object(brain.urllib.request, "urlopen", return_value=_Response(payload)):
            answer = brain._verified_reply("как выглядел диплодок")
        self.assertTrue(answer.startswith("Не знаю:"))

    def test_ege_task_counts_are_read_from_the_live_reference_page(self):
        class RawResponse(_Response):
            def read(self, _limit):
                return ("<p>Всего заданий — 19; из них по типу заданий: "
                        "с кратким ответом — 12; с развернутым ответом — 7; "
                        "Максимальный первичный балл за работу — 32. "
                        "Общее время выполнения работы — 3 часа 55 минут.</p>").encode()
        with patch.object(brain.urllib.request, "urlopen", return_value=RawResponse({})) as request:
            tasks = brain._ege_profile_math_answer("Сколько заданий в ЕГЭ по профильной математике?")
        self.assertIn("19 заданий", tasks)
        self.assertIn("12 с кратким", tasks)
        self.assertNotIn("32 первичных", tasks)
        self.assertEqual(request.call_count, 1)
        with patch.object(brain.urllib.request, "urlopen", side_effect=AssertionError("для другого года не угадываем")):
            future = brain._ege_profile_math_answer("Сколько заданий в ЕГЭ по профильной математике 2027?")
        self.assertIn("нет проверенной структуры", future)

    def test_history_dates_are_taken_from_matching_live_wikipedia_extract(self):
        source = "По данным Википедии: Великая Отечественная война (ВОВ; 22 июня 1941 — 9 мая 1945), война СССР."
        with patch.object(brain, "_verified_reply", return_value=source) as lookup:
            answer = brain._history_period_answer("Период Великой Отечественной войны")
        self.assertEqual(answer, "По данным Википедии, Великая Отечественная война шла с 22 июня 1941 года до 9 мая 1945 года.")
        lookup.assert_called_once_with("что такое Великая Отечественная война")

    def test_english_extract_is_not_returned_as_a_russian_verified_answer(self):
        self.assertIsNone(brain._russian_only_sentence("The war lasted from 1914 to 1918."))
        page = {"title": "History", "description": "historical period", "extract": "This event lasted many years."}
        self.assertIsNone(brain._brief_wiki_answer(page))

    def test_shortening_never_cuts_a_sentence_mid_thought(self):
        sentence = "Очень длинное предложение содержит важные подробности и заканчивается только здесь."
        self.assertEqual(brain._shorten("Коротко. " + sentence, max_chars=20), "Коротко.")
        self.assertEqual(brain._shorten(sentence, max_chars=20), sentence)

    def test_finalizer_preserves_long_response_and_marks_truncation(self):
        full = "Слово " * 100 + "конец."
        self.assertEqual(brain._finalize(full), full)
        truncated = brain._finalize("Ответ оборвался посреди")
        self.assertIn("Ответ может быть неполным", truncated)
        self.assertTrue(truncated.endswith("."))

    def test_no_source_model_answer_is_explicitly_unverified(self):
        with patch.object(brain.config, "get",
                          side_effect=lambda key, default=None: "local" if key == "ai_provider" else default), \
             patch.object(brain.urllib.request, "urlopen", side_effect=OSError("нет сети")), \
             patch("local_ai.ask", return_value="Свет рассеивается в атмосфере."):
            answer = "".join(brain.ask_llm_stream("почему небо голубое"))
        self.assertIn("Ответ от нейросети: ", answer)
        self.assertIn("Свет рассеивается", answer)
        self.assertFalse(re.search(r"\b(?:according|because|however)\b", answer, re.I))

    def test_calendar_dates_are_declined_and_years_are_ordinal_genitive(self):
        self.assertEqual(
            russian_text.normalize("Победа — 9 мая 1945 года."),
            "Победа — девятого мая тысяча девятьсот сорок пятого года.")
        self.assertEqual(
            russian_text.normalize("Дата 22.06.1941."),
            "Дата двадцать второго июня тысяча девятьсот сорок первого года.")
        self.assertEqual(
            russian_text.normalize("Вторая мировая война 1939–1945 гг."),
            "Втор+ая миров+ая войн+а с тысяча девятьсот тридцать девятого года по тысяча девятьсот сорок пятого года")
        self.assertEqual(russian_text.normalize("В 2026 году."), "В две тысячи двадцать шестом году.")
        self.assertEqual(russian_text.normalize("2026 года"), "две тысячи двадцать шестого года")
        self.assertEqual(
            russian_text.put_accents("Великая Отечественная война"),
            "Вел+икая От+ечественная войн+а")
        self.assertEqual(
            russian_text.normalize("Айдар на связи, сэр."),
            "Айдар на св+язи, сэр.")

    def test_speech_removes_comma_pauses_and_says_plus_minus(self):
        self.assertEqual(listener.clean_for_speech("Здравствуйте, сэр, я на связи."),
                         "Здравствуйте сэр я на связи.")
        self.assertEqual(listener.clean_for_speech("3 + 4 и 3 - 4 и 3-4; -5"),
                         "3 плюс 4 и 3 минус 4 и 3 минус 4 минус 5")
        self.assertEqual(listener.clean_for_speech("10-15 минут"),
                         "от 10 до 15 минут")
        self.assertEqual(listener.clean_for_speech("10–15 минут и 3 — 4"),
                         "от 10 до 15 минут и от 3 до 4")
        self.assertEqual(listener.clean_for_speech("1,25"), "1,25")


if __name__ == "__main__": 
    unittest.main(verbosity=2)

