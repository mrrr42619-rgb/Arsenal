# -*- coding: utf-8 -*-
import os,sys,unittest
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brain, main

class TestCalculation(unittest.TestCase):
    def test_direct_math(self):
        for question, expected in [('2 + 2','4'),('3 + 2','5'),('сколько будет 2 плюс 2','4'),
                ('корень из 144','12'),('√144','12'),('косинус 45','примерно 0,7071'),
                ('синус 30 градусов','0,5'),('тангенс 45','1'),
                ('синус 30 ответь дробью','1/2'),
                ('косинус 145 ответь дробью','Точного значения косинус 145 градусов в виде простой дроби нет; приблизительно -0,8192.'),
                ('10 процентов от 200','20'),
                ('2,5 умножить на 2','5'),('2 ^ 20','1048576')]:
            with self.subTest(question=question): self.assertEqual(brain.try_math(question),expected)
    def test_reject_invalid_dangerous(self):
        self.assertIsNone(brain.try_math('кто жил в 1917 и 1920'))
        self.assertIn('ноль',brain.try_math('2/0'))
        self.assertIn('не определён',brain.try_math('тангенс 90'))
        self.assertTrue(brain.try_math('9**999999999').startswith('Ошибка:'))
        self.assertIsNone(brain.try_math('__import__(2)'))
    def test_full_voice_command_pipeline(self):
        # Без нейросети и устройств: нормализация → слово активации → роутер → потоковый ответ.
        for question, expected in [('Арсенал 2 + 2','Получается 4.'),('Арсенал 3 + 2','Получается 5.'),('Арсенал 3 + 3','Получается 6.'),
                                   ('Арсенал косинус 45','Получается примерно 0,7071.'),
                                   ('Арсенал корень из 144','Получается 12.'),
                                   ('Арсенал 2 плюс 2','Получается 4.')]:
            with self.subTest(question=question), \
                patch.object(main,'voice_speak_stream',side_effect=lambda gen:answers.extend(gen)), \
                patch.object(main.indexer,'resolve_app',side_effect=AssertionError('калькулятор не должен искать приложения')), \
                patch('local_ai.ask',side_effect=AssertionError('модель не должна вызываться')):
                answers=[]
                main.followup_until=0
                main.handle_input(question)
                self.assertEqual(''.join(answers),expected)
    def test_plain_questions_go_to_model(self):
        brain._cache.clear()
        with patch.object(brain,'_strict_answers_enabled',return_value=False), patch.object(brain.config,'get',return_value='local'), \
             patch('local_ai.ask',return_value='Ответ модели.') as model:
            self.assertEqual(''.join(brain.ask_llm_stream('почему небо голубое')),
                             'Ответ от нейросети: Ответ модели.')
            model.assert_called_once()

if __name__=='__main__':unittest.main(verbosity=2)

