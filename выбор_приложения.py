# -*- coding: utf-8 -*-
"""
Проверка выбора приложения по голосу.

Главное правило: Арсенал сам находит САМУЮ похожую программу и сразу с ней
действует - без вопросов «подтверждаю?» и «первый или второй?».

Сравнение идёт тремя способами сразу:
  * по написанию,
  * по русскому звучанию латинского названия («медиа гет» = mediaget,
    «wi-fi dead control» = fifine Control Deck),
  * по тому, сколько слов запроса отозвалось в названии (в обе стороны).

Проверяем:
  * «wi-fi dead control» и «wi-fi Deck Control» -> fifine Control Deck;
  * «медиа гет» -> mediaget, а не «геометрия даш»;
  * «faceit античит» -> faceit anti cheat, а не просто faceit;
  * записи одного приложения склеиваются, и берётся рабочий ярлык AppsFolder,
    а не exe, который завершался с кодом 1;
  * «free fire control deck» не уезжает в fifine, если Free Fire есть;
  * «дискорд канарейка» открывает Canary, а не обычный Discord;
  * решение принимается сразу: ни одного вопроса в ответах.

Запуск:  python тест/выбор_приложения.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer  # noqa: E402
import main  # noqa: E402


def _запись(цель, вид="file", приоритет=70):
    return {"target": цель, "kind": вид, "priority": приоритет}


def _пункт(ключ, балл, цель, вид="file", приоритет=70, ещё=()):
    return {"key": ключ, "score": балл,
            "entry": _запись(цель, вид, приоритет), "ещё": list(ещё)}


БАЗА = {
    # одно приложение, две записи: exe (падал с кодом 1) и ярлык AppsFolder
    "fifine control deck": _запись(
        r"C:\Program Files (x86)\fifine Control Deck\fifine Control Deck.exe"),
    "fifine control deck exe": _запись(
        r"shell:AppsFolder\{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}"
        r"\fifine Control Deck\fifine Control Deck.exe", "shell", 95),
    "mediaget": _запись(r"C:\Program Files\MediaGet\mediaget.exe"),
    "геометрия даш": _запись(r"C:\Games\GeometryDash\GeometryDash.exe"),
    "faceit": _запись(r"C:\Program Files\FACEIT\faceit.exe"),
    "faceit anti cheat": _запись(r"shell:AppsFolder\FACEIT\faceit_ac.exe", "shell", 95),
    "discord": _запись(r"C:\Program Files\Discord\Discord.exe"),
    "discord canary": _запись(r"C:\Program Files\DiscordCanary\DiscordCanary.exe"),
    "discord ptb": _запись(r"C:\Program Files\DiscordPTB\DiscordPTB.exe"),
    "telegram": _запись(r"C:\Users\user\Telegram Desktop\Telegram.exe"),
    "telegram desktop": _запись(
        r"shell:AppsFolder\TelegramMessengerLLP.TelegramDesktop_t4vj0pshhgkwm!App",
        "shell", 95),
    "steam": _запись(r"C:\Program Files (x86)\Steam\steam.exe"),
    "adobe photoshop": _запись(r"C:\Program Files\Adobe\Photoshop.exe"),
}

БАЗА_С_FREE_FIRE = dict(БАЗА)
БАЗА_С_FREE_FIRE["free fire control deck"] = _запись(r"C:\Games\FreeFire\FFControlDeck.exe")


class ПоискПриложения(unittest.TestCase):
    """Какое приложение считается самым похожим."""

    def setUp(self):
        self.старая_база = dict(indexer.apps_db)
        indexer.apps_db.clear()
        indexer.apps_db.update(БАЗА)

    def tearDown(self):
        indexer.apps_db.clear()
        indexer.apps_db.update(self.старая_база)

    def _первый(self, фраза):
        рез = indexer.близкие_приложения(фраза)
        self.assertTrue(рез, f"ничего не найдено на «{фраза}»")
        return рез[0]

    def test_точное_имя(self):
        self.assertEqual(self._первый("открой steam")["key"], "steam")

    def test_английское_имя_по_русскому_звучанию(self):
        self.assertEqual(self._первый("открой фифин контрол дек")["key"], "fifine control deck")

    def test_wi_fi_dead_control_это_fifine(self):
        пункт = self._первый("открой wi-fi dead control")
        self.assertEqual(пункт["key"], "fifine control deck")

    def test_wi_fi_deck_control_это_fifine(self):
        self.assertEqual(self._первый("открой wi-fi deck control")["key"], "fifine control deck")

    def test_рабочий_ярлык_вместо_упавшего_exe(self):
        пункт = self._первый("открой фифин контрол дек")
        self.assertIn("AppsFolder", пункт["entry"]["target"],
                      "запускать надо ярлык AppsFolder, а не exe с кодом 1")

    def test_медиа_гет_это_mediaget(self):
        self.assertEqual(self._первый("открой медиа гет")["key"], "mediaget")

    def test_античит_это_faceit_anti_cheat(self):
        self.assertEqual(self._первый("открой faceit античит")["key"], "faceit anti cheat")

    def test_записи_одного_приложения_склеиваются(self):
        рез = indexer.близкие_приложения("открой телеграм")
        имена = [пункт["key"] for пункт in рез]
        self.assertEqual(имена.count("telegram") + имена.count("telegram desktop"), 1,
                         f"телеграм должен быть одной строкой, получили: {имена}")
        self.assertIn("AppsFolder", рез[0]["entry"]["target"])

    def test_free_fire_не_превращается_в_fifine(self):
        indexer.apps_db.clear()
        indexer.apps_db.update(БАЗА_С_FREE_FIRE)
        пункт = self._первый("открой free fire control deck")
        self.assertEqual(пункт["key"], "free fire control deck")
        self.assertGreater(пункт["score"], 90)

    def test_канарейка_не_превращается_в_обычный_дискорд(self):
        self.assertEqual(self._первый("открой дискорд канарейка")["key"], "discord canary")

    def test_птб_не_превращается_в_обычный_дискорд(self):
        self.assertEqual(self._первый("открой дискорд птб")["key"], "discord ptb")

    def test_фотошоп_находится_по_русски(self):
        self.assertEqual(self._первый("открой фотошоп")["key"], "adobe photoshop")


class РешениеПриложения(unittest.TestCase):
    """Арсенал действует сам, без вопросов."""

    def setUp(self):
        self.запуски = []
        self.ответы = []
        self.старая_база = dict(indexer.apps_db)
        self.старый_launch = indexer._launch
        self.старый_close = indexer.close_application
        self.старый_say = main._say
        self.старая_функция = indexer.близкие_приложения
        self.старый_allowed = indexer.local_allowed
        indexer.apps_db.clear()
        indexer.apps_db.update(БАЗА)
        indexer._launch = lambda entry: (self.запуски.append(entry), True)[1]
        indexer.close_application = lambda query: (self.запуски.append(query), True)[1]
        indexer.local_allowed = lambda entry, requested: True
        main._say = lambda text: self.ответы.append(text)
        main._pending_app = None

    def tearDown(self):
        indexer.apps_db.clear()
        indexer.apps_db.update(self.старая_база)
        indexer._launch = self.старый_launch
        indexer.close_application = self.старый_close
        indexer.близкие_приложения = self.старая_функция
        indexer.local_allowed = self.старый_allowed
        main._say = self.старый_say
        main._pending_app = None

    def _ни_одного_вопроса(self):
        for текст in self.ответы:
            self.assertNotIn("подтверждаю", текст, f"лишний вопрос: {текст}")
            self.assertNotIn("первый", текст, f"лишний вопрос: {текст}")

    def test_открывает_сразу_без_вопросов(self):
        self.assertTrue(main._choose_app("открой фифин контрол дек", False))
        self.assertEqual(len(self.запуски), 1)
        self._ни_одного_вопроса()

    def test_криво_услышанное_имя_тоже_открывается(self):
        self.assertTrue(main._choose_app("открой wi-fi deck control", False))
        self.assertEqual(len(self.запуски), 1)
        self._ни_одного_вопроса()

    def test_берётся_ярлык_апpsfolder(self):
        main._choose_app("открой медиа гет", False)
        self.assertIn("mediaget.exe", self.запуски[0]["target"])

    def test_запасные_записи_передаются_в_запуск(self):
        запасной = _запись(r"shell:AppsFolder\fifine!App", "shell", 95)
        indexer.близкие_приложения = lambda query, предел=3, running=None: [
            _пункт("fifine control deck", 95, r"C:\fifine\fifine.exe", ещё=[запасной])]
        main._choose_app("открой фифин", False)
        self.assertTrue(self.запуски[0].get("запасные"),
                        "если прямой exe упадёт, нужен запасной ярлык того же приложения")

    def test_слабое_совпадение_отдаём_обычному_поиску(self):
        indexer.близкие_приложения = lambda query, предел=3, running=None: [
            _пункт("непонятно что", 30, r"C:\что.exe")]
        self.assertFalse(main._choose_app("открой абракадабра", False))
        self.assertEqual(self.запуски, [])

    def test_закрытие_идёт_тем_же_путём(self):
        self.assertTrue(main._choose_app("закрой steam", True))
        self.assertEqual(self.запуски, ["steam"])

    def test_закрытие_отвечает_коротко(self):
        """
        На закрытие окна Арсенал раньше говорил «Отправил запрос на
        закрытие окна» - длинно. Теперь как везде: «Сделано, сэр.»
        """
        main._choose_app("закрой steam", True)
        self.assertEqual(self.ответы, ["Сделано, сэр."])

    def test_закрытие_через_общий_путь_тоже_коротко(self):
        main._handle_close("закрой discord")
        self.assertEqual(self.ответы[-1], "Сделано, сэр.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
