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
