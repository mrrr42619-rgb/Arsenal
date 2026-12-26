# -*- coding: utf-8 -*-
import json, os, sys, unittest
from unittest.mock import patch
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brain,main,listener

class Tests(unittest.TestCase):
 def test_ordinal_math(self):
  cases={'3 в третьей степени':'27','три в третьей степени':'27','два плюс два':'4',
         'двадцать три минус восемь':'15','2 в пятой степени':'32','косинус сорок пять':'примерно 0,7071'}
  for q,result in cases.items():
   with self.subTest(query=q):self.assertEqual(brain.try_math(q),result)
 def test_chat_end_to_end_never_opens_program_or_uses_network(self):
  for q,answer in [('Арсенал ты меня слышишь','Да, я получил вашу команду.'),
                   ('Арсенал привет','Здравствуйте!'),('Арсенал спасибо','Пожалуйста.'),
                   ('Арсенал как дела','Работаю, готов помочь.'),
                   ('Арсенал ты здесь','Да, я на связи.')]:
   with self.subTest(query=q), patch.object(main.indexer,'resolve_app',side_effect=AssertionError('не запускать приложения')), \
        patch.object(brain.urllib.request,'urlopen',side_effect=AssertionError('не запрашивать интернет')), \
        patch.object(main,'voice_speak_stream',side_effect=lambda source:out.extend(source)):
    out=[];main.followup_until=0;main.handle_input(q);self.assertEqual(''.join(out),answer)
 def test_address_formats(self):
  for mode,expected in [('sir','Сделано, сэр.'),('maam','Сделано, мэм.'),('none','Сделано.')]:
   with patch.object(listener.config,'get',return_value=mode):
    self.assertEqual(listener._apply_address_style('Сделано, сэр.'),expected)
    self.assertEqual(listener._apply_address_style('Не получилось, сэр: ошибка.'),
                     {'sir':'Не получилось, сэр: ошибка.','maam':'Не получилось, мэм: ошибка.','none':'Не получилось: ошибка.'}[mode])
    source='По данным Википедии: Писатель, сэр.'
    self.assertEqual(listener._apply_address_style(source),source)
 def test_description_has_priority_and_unknown_no_guess(self):
  class Response:
   def __init__(self,data):self.data=data
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self,n):return json.dumps(self.data,ensure_ascii=False).encode()
  base={'pageid':1,'ns':0,'title':'Ленин, Владимир Ильич','extract':'длинный текст '*100}
  data={'query':{'pages':[dict(base,description='политик и революционер')]}}
  with patch.object(brain.urllib.request,'urlopen',return_value=Response(data)):
   r=brain._verified_reply('кто такой ленин')
   self.assertEqual(r,'По данным Википедии: Ленин, Владимир Ильич — политик и революционер.')
   self.assertLess(len(r),120)
  with patch.object(brain.urllib.request,'urlopen',return_value=Response({'query':{'pages':[base]}})):
   self.assertTrue(brain._verified_reply('кто такой ленин').startswith('Не знаю:'))
 def test_answer_length_is_two_or_three_sentences(self):
  import local_ai
  # просьба «одним предложением» больше не перебивает персону
  self.assertIn('два предложения', local_ai.КОРОТКО_ПРОСЬБА)
  self.assertNotIn('одним коротким предложением', local_ai.КОРОТКО_ПРОСЬБА)
  сообщения=[{'role':'user','content':'что такое эверест'}]
  self.assertIn('два предложения', local_ai._попросить_короче(сообщения)[0]['content'])
  # подробный режим просьбу не получает
  под=[{'role':'system','content':'Отвечай подробно: четыре-шесть предложений'},
       {'role':'user','content':'Раскрой ответ подробнее'}]
  self.assertNotIn('два предложения', local_ai._попросить_короче(под)[1]['content'])
  self.assertTrue(local_ai._просят_подробно(под))
 def test_limit_allows_two_or_three_sentences(self):
  import gigachat_api
  обычный=gigachat_api._предел_ответа([{'role':'user','content':'что такое эверест'}])
  подробный=gigachat_api._предел_ответа([{'role':'system','content':'четыре-шесть предложений'}])
  self.assertGreaterEqual(обычный,300)      # два-три предложения
  self.assertGreater(подробный,обычный)     # подробный ответ длиннее
 def test_actions_are_short_nods(self):
  # на действие Арсенал говорит «Сделано, сэр.», а не длинную фразу
  self.assertEqual(main.DONE,'Сделано, сэр.')
  исходник=open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'main.py'),encoding='utf-8').read()
  self.assertNotIn('Открываю рабочее пространство',исходник)
  # подробная фраза движка уходит в журнал, а не в голос
  self.assertIn('print("[Команды] " + message)',исходник)
  self.assertIn('_say(DONE if ok and если_мало else message)',исходник)
if __name__=='__main__':unittest.main(verbosity=2)
