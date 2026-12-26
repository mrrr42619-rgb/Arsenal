# -*- coding: utf-8 -*-
"""
Проверка слова-активатора и «диктофонного» уровня микрофона.

Активатор:
  * криво услышанное слово приводится к имени из настроек
    («арселал», «ансенал», «арсинал», «таксенал» -> «арсенал»);
  * мусор перед активатором убирается («так так так», «ну», «эээ», «слушай»);
  * активатор, разорванный на два слова («арсе нал»), склеивается;
  * двойной активатор становится одним;
  * фраза без активатора не меняется, и «открой арсенал» тоже не ломается;
  * слова из настроек попадают в словарь офлайн-распознавания.

Уровень микрофона:
  * ползунок обновляется читателем микрофона, а не только циклом слуха;
  * шкала подстраивается под шум комнаты: тихая речь видна;
  * речь отличается от шума: гармоники (голос) - да, белый шум,
    гул 50 Гц и шум вентилятора - нет.

Запуск:  python тест/активатор_и_уровень.py
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import listener  # noqa: E402

try:
    import numpy as np
except Exception:
    np = None


class СловоАктиватор(unittest.TestCase):
    def test_нормальная_фраза(self):
        # Если активатор услышан верно, фраза остаётся как есть:
        # заглавные буквы и запятые не портим.
        self.assertEqual(listener.исправить_активатор("Арсенал открой стим"),
                         "Арсенал открой стим")
        self.assertEqual(listener.исправить_активатор("Арсенал, привет"),
                         "Арсенал, привет")

    def test_мусор_перед_активатором(self):
        self.assertEqual(
            listener.исправить_активатор("так так так так так так Арсенал Открой Руми"),
            "арсенал Открой Руми")

    def test_криво_услышанные_варианты(self):
        ожидания = {
            "арселал открой медиаджет": "арсенал открой медиаджет",
            "ансенал закрой стим": "арсенал закрой стим",
            "арсинал закрой хром": "арсенал закрой хром",
            "таксенал открой стим": "арсенал открой стим",
        }
        for фраза, ждём in ожидания.items():
            self.assertEqual(listener.исправить_активатор(фраза), ждём, фраза)

    def test_активатор_разорван_на_два_слова(self):
        self.assertEqual(listener.исправить_активатор("арсе нал открой стим"),
                         "арсенал открой стим")

    def test_двойной_активатор(self):
        self.assertEqual(listener.исправить_активатор("арсенал арсенал открой стим"),
                         "арсенал открой стим")

    def test_вводные_слова_впереди(self):
        self.assertEqual(listener.исправить_активатор("эээ арсенал громче"),
                         "арсенал громче")
        self.assertEqual(listener.исправить_активатор("слушай арсенал открой телеграм"),
                         "арсенал открой телеграм")

    def test_фраза_без_активатора_не_меняется(self):
        for фраза in ("открой стим", "какой сейчас час", ""):
            self.assertEqual(listener.исправить_активатор(фраза), фраза)

    def test_название_программы_не_превращается_в_обращение(self):
        self.assertEqual(listener.исправить_активатор("открой арсенал"), "открой арсенал")
        self.assertEqual(listener.исправить_активатор("скажи арсенал привет"),
                         "скажи арсенал привет")

    def test_имя_активатора_берётся_из_настроек(self):
        главное, варианты = listener._варианты_активатора()
        self.assertEqual(главное, str(config.get("wake_word") or "арсенал").lower())
        self.assertIn(главное, варианты)

    def test_варианты_из_настроек_попадают_в_словарь(self):
        словарь = listener.словарь_распознавания()
        главное, _варианты = listener._варианты_активатора()
        self.assertIn(главное, словарь)
        self.assertIn("так", словарь, "частые заикания тоже подсказываем модели")


@unittest.skipIf(np is None, "нужен numpy")
class УровеньМикрофона(unittest.TestCase):
    """Ползунок и различение речи от шума."""

    def setUp(self):
        self.старое = listener._wave_enabled
        listener.set_wave_enabled(True)
        listener._шумовой_пол[0] = 40.0

    def tearDown(self):
        listener.set_wave_enabled(self.старое)

    def _голос(self, амплитуда=800, частота=150):
        длительность = 0.03
        время = np.arange(int(listener.SAMPLE_RATE * длительность)) / listener.SAMPLE_RATE
        сигнал = sum((амплитуда / (к + 1)) * np.sin(2 * np.pi * частота * (к + 1) * время)
                     for к in range(6))
        return сигнал.astype("<i2")

    def _шум(self, амплитуда=800):
        return np.random.normal(0, амплитуда / 3,
                                int(listener.SAMPLE_RATE * 0.03)).clip(-32768, 32767).astype("<i2")

    def _гул(self, амплитуда=900):
        время = np.arange(int(listener.SAMPLE_RATE * 0.03)) / listener.SAMPLE_RATE
        return (амплитуда * np.sin(2 * np.pi * 50 * время)
                + амплитуда * 0.3 * np.sin(2 * np.pi * 100 * время)).astype("<i2")

    def test_читатель_обновляет_ползунок(self):
        listener._запомнить_уровень_микрофона(self._голос())
        self.assertGreater(listener.wave_level(False), 0.2,
                           "ползунок должен двигаться от голоса у микрофона")

    def test_тишина_даёт_ноль(self):
        listener._запомнить_уровень_микрофона(np.zeros(int(listener.SAMPLE_RATE * 0.03),
                                                       dtype="<i2"))
        self.assertEqual(listener.wave_level(False), 0.0)

    def test_тихая_речь_видна(self):
        for _ in range(40):
            listener._запомнить_уровень_микрофона(self._голос(амплитуда=1400))
        тихий = listener.wave_level(False)
        self.assertGreater(тихий, 0.1, "тихую речь рядом с микрофоном тоже видно")

    def test_выключенный_ползунок_молчит(self):
        listener.set_wave_enabled(False)
        listener._запомнить_уровень_микрофона(self._голос())
        self.assertEqual(listener.wave_level(False), 0.0)

    def test_голос_считается_речью(self):
        блок = self._голос()
        self.assertTrue(listener._речевой_блок(блок, listener._rms(блок)))

    def test_тихий_голос_тоже_речь(self):
        блок = self._голос(амплитуда=120)
        self.assertTrue(listener._речевой_блок(блок, listener._rms(блок)),
                        "тихую речь у микрофона надо ловить")

    def test_шум_не_считается_речью(self):
        for блок in (self._шум(), self._гул(), self._шум(400)):
            self.assertFalse(listener._речевой_блок(блок, listener._rms(блок)),
                             "вентилятор, гул и шипение не должны включать запись")

    def test_уровень_не_залипает(self):
        listener._запомнить_уровень_микрофона(self._голос())
        time.sleep(0.35)
        self.assertEqual(listener.wave_level(False), 0.0,
                         "старый уровень не должен показываться вечно")


if __name__ == "__main__":
    unittest.main(verbosity=2)
