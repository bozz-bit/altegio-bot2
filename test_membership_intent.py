import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from membership_intent import comment_prepayment,resolve_membership_intent

class MembershipIntentTests(unittest.IsolatedAsyncioTestCase):
 def test_amount_requires_one_explicit_meaningful_prepayment(self):
  for text,value in [('пред 500к',500000),('ост 2/5 пред 200 000',200000),('пред 500.000',500000),('пред 10 000',10000),('пред 9 999',None),('пред 500',None),('пред 200000 пред 300000',None)]:
   self.assertEqual(comment_prepayment(text),value,text)
 async def test_only_exact_unique_certificate_and_absent_membership_can_open_purchase(self):
  parsed=dict(membership_visit=True,membership_topup=True,membership_session=1,payments=[{'method':'transfer','amount':600000}],membership_type_name='Комплекс 1',membership_total_visits=5)
  alt=NS(_raw_record=AsyncMock(return_value={'comment':'пред 500к'}))
  appt=NS(id=10,client_id=20)
  card={'id':500,'balance':500000,'expiration_date':None,'status':{'slug':'active'},'type':{'item_type_id':4}}
  with patch('membership_intent.client_loyalty',new=AsyncMock(return_value={'abonements':[],'certificates':[card]})):
   result=await resolve_membership_intent(parsed,appt,alt)
   self.assertTrue(result['membership_purchase']);self.assertFalse(result['membership_topup'])
   self.assertEqual(result['certificate_used'],500000)
  for members,cards in [([{'id':80}],[card]),([],[card,dict(card,id=501)]),([],[dict(card,balance=499999)]),([],[dict(card,expiration_date='2020-01-01T00:00:00')])]:
   with patch('membership_intent.client_loyalty',new=AsyncMock(return_value={'abonements':members,'certificates':cards})):
    self.assertIs(await resolve_membership_intent(parsed,appt,alt),parsed)
  alt._raw_record.reset_mock()
  await resolve_membership_intent(dict(parsed,membership_session=2),appt,alt)
  alt._raw_record.assert_not_awaited()

class OwnerMembershipRuleTests(unittest.IsolatedAsyncioTestCase):
 base=dict(membership_visit=True,membership_session=1,payments=[{'method':'cash','amount':1687000}],membership_type_name='Комплекс 3',membership_total_visits=7)
 async def rule(self,members,**changes):
  from membership_intent import owner_membership_rule
  with patch('membership_intent.client_loyalty',new=AsyncMock(return_value={'abonements':members,'certificates':[]})):
   return await owner_membership_rule(dict(self.base,**changes),NS(id=1,client_id=2),NS(_raw_record=AsyncMock(return_value={'client':{'id':2}})))
 async def test_no_membership_means_new_purchase(self):
  result=await self.rule([])
  self.assertTrue(result['membership_purchase'])
 async def test_existing_membership_means_debt_payment(self):
  with patch('financial_context.financial_context',new=AsyncMock(return_value={'debt':941700})):
   result=await self.rule([{'id':9,'status':{'slug':'active'}}],membership_session=3,membership_purchase=True)
  self.assertTrue(result['membership_topup']);self.assertFalse(result.get('membership_purchase'))
 async def test_paid_off_membership_keeps_new_purchase(self):
  with patch('financial_context.financial_context',new=AsyncMock(return_value={'debt':0})):
   result=await self.rule([{'id':9,'status':{'slug':'active'}}],membership_purchase=True)
  self.assertTrue(result['membership_purchase']);self.assertFalse(result.get('membership_topup'))
 async def test_new_purchase_needs_type_not_first_session(self):
  # Owner 16.12.2026: nothing to redeem the session on -> open the reported membership as its first session.
  result=await self.rule([],membership_session=3)
  self.assertTrue(result['membership_purchase']);self.assertEqual(result['membership_session'],1)
  self.assertFalse((await self.rule([],membership_type_name=None)).get('membership_purchase'))
 async def test_no_money_today_opens_with_all_prepayment_certificates(self):
  from membership_intent import owner_membership_rule
  card={'id':500,'balance':300000,'expiration_date':None,'status':{'slug':'active'},'type':{'item_type_id':4}}
  cards=[card,dict(card,id=501,balance=800000)]
  parsed=dict(self.base,payments=[],membership_type_name='Комплекс 1',membership_total_visits=5)
  with patch('membership_intent.client_loyalty',new=AsyncMock(return_value={'abonements':[],'certificates':cards})):
   result=await owner_membership_rule(parsed,NS(id=1,client_id=2),NS())
  self.assertTrue(result['membership_purchase']);self.assertEqual(result['certificate_used'],1100000)
  with patch('membership_intent.client_loyalty',new=AsyncMock(return_value={'abonements':[],'certificates':[]})):
   self.assertIs(await owner_membership_rule(parsed,NS(id=1,client_id=2),NS()),parsed)
  with patch('membership_intent.client_loyalty',new=AsyncMock(return_value={'abonements':[{'id':9,'status':{'slug':'active'}}],'certificates':cards})):
   self.assertIs(await owner_membership_rule(parsed,NS(id=1,client_id=2),NS()),parsed)
 async def test_promo_or_services_are_left_alone(self):
  self.assertFalse((await self.rule([],promo=True)).get('membership_purchase'))
  self.assertFalse((await self.rule([],main_services=[{'name':'x','price':1}])).get('membership_purchase'))

class GiftSessionTests(unittest.TestCase):
 def test_gift_procedure_is_bonus_session(self):
  from report_parser import apply_report_dates
  text='Визит по абонементу\nЗоны: Комплекс3 (1/7) +1 процедура в подарок от руководителя'
  result=apply_report_dates({'membership_visit':True},[{'role':'user','content':text}])
  self.assertEqual(result.get('membership_bonus_visits'),1)
