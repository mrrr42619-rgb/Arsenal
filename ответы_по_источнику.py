# -*- coding: utf-8 -*-
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brain
import config


def page(id=1, title="Сталин, Иосиф Виссарионович",
         extract="Иосиф Виссарионович Сталин — советский государственный деятель.", **more):
    return dict(pageid=id, ns=0, title=title, extract=extract, **more)


def mock_open(body):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, n):
            return json.dumps(body, ensure_ascii=False).encode()

    return Response()


class TestVerified(unittest.TestCase):
    def setUp(self):
        brain._cache.clear()

    def test_cited_original_extract_not_llm(self):
        data = {"query": {"pages": [page()]}}
        with patch.object(brain.urllib.request, "urlopen", return_value=mock_open(data)) as req, \
             patch("local_ai.ask", side_effect=AssertionError("модель не должна отвечать")), \
             patch.object(brain, "_ask_gigachat", side_effect=AssertionError("модель не должна отвечать")), \
             patch("builtins.print") as out:
            reply = "".join(brain.ask_llm_stream("кто такой сталин"))
            self.assertIn("Иосиф Виссарионович Сталин", reply)
            self.assertIn("По данным Википедии", reply)
            self.assertTrue(any("https://ru.wikipedia.org/wiki/" in str(c)
                                for c in out.call_args_list))
            self.assertEqual(req.call_count, 1)

    def test_failed_disambiguated_and_missing_do_not_guess_in_wikipedia(self):
        cases = [
            {"query": {"pages": [page(pageprops={"disambiguation": ""})]}},
            {"query": {"pages": [{"title": "Несуществующая", "ns": 0, "missing": True}]}},
            {"query": {"pages": [page(), page(id=2, title="Другой Сталин")]}},
            {"error": {"code": "bad"}},
        ]
        for data in cases:
            with self.subTest(data=data), \
                 patch.object(brain.urllib.request, "urlopen", return_value=mock_open(data)):
                self.assertTrue(brain._verified_reply("кто такой сталин").startswith("Не знаю:"))
        with patch.object(brain.urllib.request, "urlopen", side_effect=OSError("нет сети")):
            self.assertTrue(brain._verified_reply("кто такой Сталин").startswith("Не знаю:"))

    def test_questions_without_safe_topic_are_not_misrepresented(self):
        with patch.object(brain.urllib.request, "urlopen", side_effect=AssertionError("сеть не нужна")):
            for query in ["когда умер сталин", "почему небо голубое", "придумай загадку"]:
                self.assertTrue(brain._verified_reply(query).startswith("Не знаю:"))

    def test_math_and_rounding_no_network(self):
        with patch.object(brain.urllib.request, "urlopen", side_effect=AssertionError("сеть не нужна")):
            self.assertEqual(brain.ask_llm("3+3"), "Получается 6.")
            self.assertEqual(brain.ask_llm("1/3"), "Получается примерно 0,3333.")
            self.assertEqual(brain.ask_llm("2/0"), "Деление на ноль невозможно.")

    def test_old_cache_does_not_override_strict(self):
        brain._cache["local:кто такой сталин"] = "ошибочный ответ модели"
        with patch.object(brain.urllib.request, "urlopen", side_effect=OSError("нет сети")), \
             patch.object(brain, "_model_fallback",
                          return_value="Ответ от нейросети:  новый ответ"):
            answer = brain.ask_llm("кто такой сталин")
            self.assertIn("от нейросети", answer)
            self.assertIn("новый ответ", answer)

    def test_verification_setting_can_be_switched_on_and_off(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled), patch.object(
                    config, "get",
                    side_effect=lambda key, default=None, value=enabled:
                    value if key == "verified_answers" else default):
                self.assertEqual(brain._strict_answers_enabled(), enabled)

    def test_model_mixed_english_is_rewritten_before_speaking(self):
        mixed = ("В Fortnite Battle Royale игроки compete, "
                 "чтобы быть последним alive.")
        def setting(key, default=None):
            return "local" if key == "ai_provider" else default
        with patch.object(config, "get", side_effect=setting), \
             patch("local_ai.ask", return_value=(
                 "В режиме «Королевская битва» игроки соревнуются, "
                 "чтобы остаться последними в живых.")):
            answer = brain._label_model_answer(mixed)
        self.assertTrue(answer.startswith("Ответ от нейросети: "))
        self.assertNotIn("compete", answer.lower())
        self.assertNotIn("alive", answer.lower())

    def test_current_bitcoin_price_uses_live_market_data(self):
        payload = {"bitcoin": {"usd": 70123.45, "rub": 6500000,
                               "last_updated_at": 1776900000}}
        with patch.object(brain.urllib.request, "urlopen",
                          return_value=mock_open(payload)) as request:
            answer = brain._bitcoin_price_answer("Сколько сейчас стоит Bitcoin")
            self.assertIn("CoinGecko", answer)
            self.assertIn("70 123,45 доллара США", answer)
            self.assertEqual(request.call_count, 1)

    def test_largest_animal_question_is_answered_from_relevant_article(self):
        article = page(title="Синий кит", extract=(
            "Синий кит — крупнейшее животное, когда-либо жившее на Земле."))
        payload = {"query": {"pages": [article]}}
        with patch.object(brain.urllib.request, "urlopen",
                          return_value=mock_open(payload)):
            answer = brain._largest_animal_answer(
                "самое большое существо на планете Земля")
            self.assertIn("синий кит", answer.lower())
            self.assertIn("животных", answer.lower())

    def test_unchecked_setting_uses_selected_model_without_source_requests(self):
        def setting(key, default=None):
            return {"ai_provider": "local", "verified_answers": False}.get(key, default)

        with patch.object(config, "get", side_effect=setting), \
             patch.object(brain.urllib.request, "urlopen",
                          side_effect=AssertionError("поиск источников выключен")), \
             patch("local_ai.ask", return_value="Модельный ответ без проверки.") as model:
            self.assertEqual(brain.ask_llm("какой-нибудь вопрос"),
                             "Ответ от нейросети: Модельный ответ без проверки.")
            model.assert_called_once()

    def test_unverified_answer_is_clearly_labeled_not_as_fact(self):
        def setting(key, default=None):
            if key == "ai_provider":
                return "local"
            if key == "verified_answers":
                return True
            return default

        with patch.object(config, "get", side_effect=setting), \
             patch.object(brain.urllib.request, "urlopen", side_effect=OSError("нет сети")), \
             patch("local_ai.ask", return_value="Небо кажется голубым из-за рассеяния света."):
            answer = brain.ask_llm("почему небо голубое")
            self.assertIn("Ответ от нейросети: ", answer)
            self.assertIn("рассеяния света", answer)

    def test_natural_year_questions_extract_a_supported_year(self):
        gta = page(title="Grand Theft Auto V", extract=(
            "Grand Theft Auto V — компьютерная игра. "
            "Игра была выпущена 17 сентября 2013 года."))
        baptism = page(title="Крещение Руси", extract=(
            "Крещение Руси — событие принятия христианства. "
            "Согласно летописи, крещение произошло в 988 году."))
        with patch.object(brain.urllib.request, "urlopen", side_effect=[
            mock_open({"query": {"pages": [gta]}}),
            mock_open({"query": {"pages": [baptism]}}),
        ]):
            self.assertIn("2013 году", brain._verified_reply("в каком году была gta v"))
            self.assertIn("988 годом", brain._verified_reply("какой год крещения руси"))

    def test_current_date_never_goes_to_the_small_local_model(self):
        expected = "Сегодня воскресенье, 23 августа 2026 года, сэр."
        with patch("skills.get_time_and_date", return_value=expected) as clock, \
             patch.object(brain.urllib.request, "urlopen",
                          side_effect=AssertionError("для локальной даты сеть не нужна")), \
             patch("local_ai.ask", side_effect=AssertionError("дату не спрашиваем у Qwen")):
            self.assertEqual(brain.ask_llm("какая сегодня дата"), expected)
        clock.assert_called_once()

    def test_internet_status_is_probed_instead_of_guessed(self):
        brain._INTERNET_STATUS_CACHE.update(until=0.0, online=None)
        with patch.object(brain.urllib.request, "urlopen",
                          return_value=mock_open({})) as request:
            self.assertEqual(brain.try_fast_fact("Арсенал, у тебя есть доступ в интернет"),
                             "Да, сейчас доступ к интернету есть.")
        request.assert_called_once()
        brain._INTERNET_STATUS_CACHE.update(until=0.0, online=None)
        with patch.object(brain.urllib.request, "urlopen", side_effect=OSError("offline")):
            self.assertEqual(brain.try_fast_fact("у тебя есть доступ в интернет"),
                             "Сейчас не удалось подключиться к интернету.")

    def test_hybrid_answers_use_cloud_first_then_local_fallback(self):
        class Cloud:
            calls = 0
            def available(self): return True
            def ask(self, messages):
                self.calls += 1
                return "Проверенный ответ облачной модели."
        cloud = Cloud()
        setting = lambda key, default=None: "hybrid" if key == "ai_provider" else default
        with patch.object(config, "get", side_effect=setting), \
             patch.object(brain, "gigachat_api", cloud), \
             patch("local_ai.ask", return_value="Локальный ответ") as local:
            answer = brain._model_fallback("Объясни тему")
        self.assertIn("Ответ от нейросети", answer)
        self.assertIn("облачной модели", answer)
        self.assertEqual(cloud.calls, 1)
        local.assert_not_called()

    def test_hybrid_uses_local_model_when_cloud_is_unavailable(self):
        class Cloud:
            def available(self): return False
        setting = lambda key, default=None: "hybrid" if key == "ai_provider" else default
        with patch.object(config, "get", side_effect=setting), \
             patch.object(brain, "gigachat_api", Cloud()), \
             patch("local_ai.ask", return_value="Резервный локальный ответ") as local:
            answer = brain._model_fallback("Объясни тему")
        self.assertIn("Резервный локальный ответ", answer)
        local.assert_called_once()

    def test_oxygen_emergency_answer_is_conservative_and_not_a_guessed_duration(self):
        answer = brain.try_fast_fact("Сколько человек может продержаться без воздуха?")
        self.assertIn("Единого точного срока нет", answer)
        self.assertIn("четыре–шесть минут", answer)
        self.assertIn("112 или 103", answer)
        self.assertIn("Красного Креста", answer)


if __name__ == "__main__":
    unittest.main(verbosity=2)

