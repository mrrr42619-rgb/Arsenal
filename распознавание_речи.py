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

    def test_google_is_used_directly_without_whisper(self):
        class FakeRecognizer:
            def __init__(self): self.calls = 0
            def recognize_google(self, audio, language, show_all=False):
                self.calls += 1
                return {"alternative": [{"transcript": "Арсенал, привет", "confidence": 0.93}]}
        recognizer = FakeRecognizer()
        with patch.object(listener, "_интернет_есть", return_value=True), \
             patch.object(listener, "_recognize_offline", return_value="") as vosk:
            result = listener._recognize_bilingual(recognizer, object())
        self.assertEqual(result, "Арсенал, привет")
        self.assertEqual(recognizer.calls, 1)
        vosk.assert_not_called()
        self.assertFalse(hasattr(listener, "_recognize_whisper"))

    def test_google_without_text_does_not_switch_to_offline(self):
        """
        Google не разобрал фразу - офлайн сам не включается.

        Распознаватель теперь переключает только человек, в настройках.
        Иначе получалось самопереключение: выбрал Google, а слушает уже
        другой движок, и непонятно, почему ответ не тот.
        """
        class FakeRecognizer:
            def recognize_google(self, *_args, **_kwargs):
                return {"alternative": []}
        with patch.object(listener, "_интернет_есть", return_value=True), \
             patch.object(listener, "_recognize_offline", return_value="привет") as vosk:
            result = listener._recognize_bilingual(FakeRecognizer(), object())
        self.assertEqual(result, "")
        vosk.assert_not_called()

    def test_offline_mode_works_without_internet(self):
        """
        Режим «офлайн»: интернет не нужен вообще.

        Раньше распознавание было только через Google, и без сети Арсенал
        глох целиком. Теперь в офлайн-режиме Google не вызывается.
        """
        class FakeRecognizer:
            def __init__(self):
                self.calls = 0
            def recognize_google(self, *_args, **_kwargs):
                self.calls += 1
                return {"alternative": []}
        распознаватель = FakeRecognizer()
        with patch.object(listener, "режим_распознавания", return_value="offline"), \
             patch.object(listener, "_recognize_offline", return_value="открой блокнот") as офлайн:
            result = listener._recognize_bilingual(распознаватель, object())
        self.assertEqual(result, "открой блокнот")
        self.assertEqual(распознаватель.calls, 0)
        офлайн.assert_called_once()

    def test_speech_chunk_does_not_end_after_conjunction_i(self):
        text = "слово " * 7 + "и продолжение текста, которое идёт дальше."
        cut = listener._find_cut(text, listener.FIRST_CHUNK_CHARS)
        self.assertIn("и продолжение", text[:cut])
        self.assertNotRegex(text[:cut].rstrip(), r"\bи$")



if __name__ == "__main__":
    unittest.main(verbosity=2)
