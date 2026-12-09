import copy,unittest
from types import SimpleNamespace
from altegio import AltegioError
from executor import execute
from visit_closing import membership_balance
from bonus_balances import load_known_bonuses,clinic_visit_number
import test_closing as fixtures
import test_auto_closing as automatic
from test_rules import SYMBAT

class BonusBalanceTests(unittest.IsolatedAsyncioTestCase):
 def setUp(self):
  self.f=fixtures.ClosingTests();self.f.setUp()
  self.f.member['type']['united_balance_services_count']=5
  self.f.member['united_balance']=6
 def tearDown(self):self.f.tearDown()
 async def test_bonus_redemption_and_persistent_denominator(self):
  plan=await self.f.prepared('membership')
  payment=plan.execution_quote['payments'][0]
  self.assertEqual((payment['before'],payment['nominal_total'],payment['total']),(6,5,6))
  result=await execute(plan,self.f.alt,self.f.store)
  self.assertNotIn('❌',result,result)
  self.assertEqual(self.f.member['united_balance'],5)
  self.assertEqual(self.f.created['comment'],'ост 5/6')
  other=SimpleNamespace(location_id=self.f.alt.location_id)
  load_known_bonuses(self.f.store,other,20)
  self.assertEqual(membership_balance(self.f.member,effective_total=other._membership_bonus_totals[80]),(5,6))
 async def test_unapproved_extra_visits_or_changed_balance_do_not_write(self):
  self.f.member['united_balance']=7
  with self.assertRaises(AltegioError):await self.f.prepared('membership')
  self.assertFalse(self.f.posts)
  self.f.member['united_balance']=6
  plan=await self.f.prepared('membership')
  self.f.member['united_balance']=7
  result=await execute(plan,self.f.alt,self.f.store)
  self.assertIn('Ничего',result)
  self.assertFalse(self.f.posts)
 def test_clinic_visit_and_explicit_membership_session_are_distinguished(self):
  self.assertTrue(clinic_visit_number([{'role':'user','content':'Второе посещение\nСлед сеанс 24 января'}]))
  self.assertFalse(clinic_visit_number([{'role':'user','content':'2 сеанс\nСлед запись 24 января'}]))
  self.assertFalse(clinic_visit_number([{'role':'user','content':'Второе посещение по абонементу'}]))

class BonusReportCountTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.f=automatic.AutomaticClosingTests();await self.f.asyncSetUp()
  self.f.parser.return_value=dict(SYMBAT,membership_total_visits=5,membership_session=2)
  async def prepared(plan,alt):
   plan.execution_quote={'payments':[{'kind':'pay_membership','method':{'loyalty_abonement_id':80},'before':6,'total':6,'nominal_total':5,'bonus_visits':1}]}
   return []
  self.f.prepare.side_effect=prepared
 async def asyncTearDown(self):await self.f.asyncTearDown()
 async def test_paid_total_and_clinic_visit_number_do_not_trigger_extra_question(self):
  key=self.f.add(text='Сымбат 09:00\nПо абонементу\nВторое посещение\nДата 2.11\nСлед сеанс 31 января 9:00')
  await self.f.engine.process(self.f.engine.queue.case(key))
  self.assertEqual(self.f.engine.queue.case(key)['state'],'done')
 async def test_explicit_wrong_session_follows_altegio(self):
  # Owner rule 2026-12-09: the session number follows Altegio's balance; a miscounted report does not stop the visit.
  key=self.f.add(text='Сымбат 09:00\nПо абонементу\n2 сеанс\nДата 2.11\nСлед сеанс 31 января 9:00')
  await self.f.engine.process(self.f.engine.queue.case(key))
  self.f.execute.assert_awaited_once()
