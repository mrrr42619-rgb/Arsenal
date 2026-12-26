# -*- coding: utf-8 -*-
"""Регрессионные тесты выбора гипотез распознавания речи без микрофона и сети."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import listener


class SpeechRecognitionTests(unittest.TestCase):
    def test_reads_google_nbest_result(self):
        result = listener._best_google_transcript({
            "alternative": [
                {"transcript": "Арсенал открой калькулятор", "confidence": 0.91},
                {"transcript": "Арсенал, открой калькулятор"},
            ],
            "final": True,
        })
        self.assertEqual(result, "Арсенал открой калькулятор")

    def test_wake_word_can_break_a_near_tie(self):
        result = listener._best_google_transcript({
            "alternative": [
                {"transcript": "Сериал открой калькулятор", "confidence": 0.84},
                {"transcript": "Арсенал открой калькулятор", "confidence": 0.78},
            ],
            "final": True,
        })
        self.assertEqual(result, "Арсенал открой калькулятор")

    def test_confidence_remains_more_important_than_command_keywords(self):
        result = listener._best_google_transcript({
            "alternative": [
                {"transcript": "Сегодня хорошая погода", "confidence": 0.94},
                {"transcript": "Арсенал выключи компьютер", "confidence": 0.30},
            ],
            "final": True,
        })
        self.assertEqual(result, "Сегодня хорошая погода")

    def test_legacy_string_result_is_supported(self):
        self.assertEqual(listener._best_google_transcript("Арсенал, сколько времени?"),
                         "Арсенал, сколько времени?")

    def test_selection_does_not_rewrite_words(self):
        original = "Арсенал, открой YouTube и найди ролик про Байкал"
        self.assertEqual(listener._best_google_transcript({
            "alternative": [{"transcript": original, "confidence": 0.99}]
        }), original)

    def test_low_confidence_google_result_is_checked_by_whisper(self):
        class FakeRecognizer:
            def recognize_google(self, audio, language, show_all=False):
                return {"alternative": [{
                    "transcript": "Арсенал открой калькулятор", "confidence": 0.42
                }]}
        with patch.object(listener, "_recognize_whisper",
                          return_value="Арсенал закрой браузер") as whisper, \
             patch.object(listener, "_recognize_offline", return_value=""):
            result = listener._recognize_bilingual(FakeRecognizer(), object())
        whisper.assert_called_once()
        self.assertEqual(result, "Арсенал закрой браузер")

    def test_high_confidence_google_result_avoids_slow_local_inference(self):
        class FakeRecognizer:
            def recognize_google(self, audio, language, show_all=False):
                return {"alternative": [{
                    "transcript": "Арсенал открой калькулятор", "confidence": 0.98
                }]}
        with patch.object(listener, "_recognize_whisper", return_value="") as whisper:
            result = listener._recognize_bilingual(FakeRecognizer(), object())
        whisper.assert_not_called()
        self.assertEqual(result, "Арсенал открой калькулятор")

    def test_google_whisper_disagreement_prefers_whisper_unless_google_is_certain(self):
        self.assertEqual(listener._combine_google_and_whisper(
            "Арсенал открой калькулятор", 0.45, "Арсенал закрой браузер"),
            "Арсенал закрой браузер")
        self.assertEqual(listener._combine_google_and_whisper(
            "Арсенал открой калькулятор", 0.98, "Арсенал закрой браузер"),
            "Арсенал открой калькулятор")


if __name__ == "__main__":
    unittest.main(verbosity=2)
