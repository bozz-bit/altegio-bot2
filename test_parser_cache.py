import copy,sqlite3,unittest
from unittest.mock import AsyncMock
from parser_cache import CachedParser
from local_clarifications import patch_payment_method
from test_rules import SYMBAT

SOURCE='Мадина 14:00\nПо аб N2 2/3\nПоследняя оплата за абонемент 825000\nСлед сеанс 09.01 14:00\nДата визита: 04.12.2026'
QUESTION='Последняя оплата за абонемент 825.000 — наличными или переводом?'
def previous(**kw):
 p=copy.deepcopy(SYMBAT)
 p.update(client='Мадина',time='14:00',report_date={'day':4,'month':12,'year':2026},membership_topup=True,
          membership_visit=True,payments=[],total=825000,questions=[QUESTION])
 p.update(kw);return p

class LocalPaymentTests(unittest.TestCase):
 def test_unambiguous_method_only_and_matching_amount_answers(self):
  for answer,expected in [('наличными','cash'),('825 000 переводом','transfer'),('Оплата: переводом на карту','transfer'),('Перевод:825000','transfer')]:
   with self.subTest(answer=answer):
    result=patch_payment_method(answer,QUESTION,previous())
    self.assertEqual(result['payments'],[{'method':expected,'amount':825000}])
    self.assertEqual(result['questions'],[])
 def test_conflicting_amounts_mixed_questions_and_unknown_funding_never_get_guessed(self):
  cases=[('800000 переводом',QUESTION,previous()),('наличными и переводом',QUESTION,previous()),
         ('переводом. Сумма другая',QUESTION,previous()),('переводом','Какой долг и способ оплаты?',previous()),
         ('переводом',QUESTION,previous(total=None)),('переводом',QUESTION,previous(pledge=300000)),
         ('переводом',QUESTION,previous(payments=[{'method':'cash','amount':100000}])),
         ('переводом',QUESTION,previous(questions=[QUESTION,'Уточните сумму сертификата.']))]
  for answer,question,parsed in cases:
   with self.subTest(answer=answer,question=question):self.assertIsNone(patch_payment_method(answer,question,parsed))

class CacheClarificationTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.db=sqlite3.connect(':memory:');self.ai=AsyncMock(return_value=previous());self.cache=CachedParser(self.db,self.ai)
 async def asyncTearDown(self):self.db.close()
 async def test_followup_uses_exact_previous_extraction_without_second_ai_call(self):
  await self.cache(SOURCE,owner=1,location=10)
  history=[{'role':'user','content':SOURCE},{'role':'assistant','content':QUESTION}]
  result=await self.cache('переводом',owner=1,location=10,history=history)
  self.assertEqual(self.ai.await_count,1)
  self.assertEqual(result['payments'],[{'method':'transfer','amount':825000}])
  self.assertEqual(result['report_date'],{'day':4,'month':12,'year':2026})
 async def test_context_and_custom_memory_cannot_reuse_another_reports_extraction(self):
  await self.cache(SOURCE,owner=1,location=10)
  history=[{'role':'user','content':SOURCE},{'role':'assistant','content':QUESTION}]
  await self.cache('переводом',owner=1,location=11,history=history)
  self.assertEqual(self.ai.await_count,2)
  await self.cache('наличными',owner=1,location=10,history=history,memories=[{'kind':'terminology','trigger':'особая оплата','rule':'Неизвестное общее правило пользователя.'}])
  self.assertEqual(self.ai.await_count,3)
 async def test_missing_next_date_uses_template_without_ai(self):
  result=await self.cache('Гуля 11:30\nПо аб N1 4/5\nПолностью оплачен\nДата визита: 04.12.2026',owner=1,location=10)
  self.ai.assert_not_awaited();self.assertIsNone(result['next_visit'])
