import copy
import unittest
from unittest.mock import patch
from datetime import date
from altegio import AltegioError
from executor import prepare_plan,execute
from rules import build_plan
from closing_policy import opening_payment_enough
from test_altegio import LOCATION
import test_visit_checkout as checkout
import test_membership_purchase as purchase

class OpeningThresholdTests(unittest.IsolatedAsyncioTestCase):
 def test_integer_threshold_never_rounds_down(self):
  self.assertFalse(opening_payment_enough(700000,233333))
  self.assertTrue(opening_payment_enough(700000,233334))
  self.assertTrue(opening_payment_enough(600000,200000))
 async def test_purchase_below_one_third_never_writes(self):
  f=purchase.PurchaseTests();f.setUp()
  try:
   f.cards[0]['balance']=0
   with self.assertRaisesRegex(AltegioError,'1/3'):
    await f.prepared(debt=600000,certificate_used=0,payments=[{'method':'transfer','amount':100000}])
   self.assertFalse(f.f.posts)
  finally:f.tearDown()

class MembershipAdvanceTests(unittest.IsolatedAsyncioTestCase):
 def setUp(self):
  self.f=checkout.VisitCheckoutTests();self.f.setUp()
  self.f.f.sold=True;self.f.f.cards[0]['balance']=0;self.f.f.remaining=0
  self.f.current.member['united_balance']=1
  self.f.f.sale['state']['payment_transactions']=[{'id':400,'document_id':210,'sale_item_id':200,'amount':700000,'account_id':90}]
 def tearDown(self):self.f.tearDown()
 async def prepared(self):
  r=purchase.report(membership_purchase=False,membership_visit=True,pledge=300000,pledge_method='transfer',payments=[],total=300000,
                    membership_session=9,debt=None,prepayment_left=None,membership_type_name=None,membership_price=None)
  p=build_plan(r,date(2026,12,5),LOCATION)
  self.assertFalse(p.questions,p.questions);p.appointment_id,p.client_id=10,20
  await prepare_plan(p,self.f.alt);return p
 async def test_last_old_session_plus_new_certificate_keeps_money_in_current_visit(self):
  p=await self.prepared()
  self.assertEqual(p.execution_quote['visit_checkout']['mode'],'advance')
  result=await execute(p,self.f.alt,self.f.store)
  self.assertNotIn('❌',result,result)
  self.assertEqual(self.f.current.member['united_balance'],0)
  self.assertEqual(sum(c['balance'] for c in self.f.f.cards),300000)
  self.assertEqual(self.f.current.created['comment'],'пред 300000')
  self.assertEqual(self.f.current.raw['attendance'],1)
  self.assertEqual(self.f.f.remaining,0)
  self.assertEqual(sum(t['amount'] for t in self.f.current.sale['state']['payment_transactions']),300000)
  self.assertFalse(any(item['product']==300 for item in self.f.created))
  count=len(self.f.current.posts)
  await execute(p,self.f.alt,self.f.store)
  self.assertEqual(len(self.f.current.posts),count)
 async def test_nonlast_session_or_old_debt_stops_before_any_sale(self):
  self.f.current.member['united_balance']=2
  with self.assertRaisesRegex(AltegioError,'ровно один'):await self.prepared()
  self.assertFalse(self.f.current.posts)
  self.f.current.member['united_balance']=1;self.f.f.remaining=100000
  self.f.f.sale['state']['payment_transactions'][0]['amount']=600000
  with self.assertRaisesRegex(AltegioError,'старого абонемента есть долг'):await self.prepared()
  self.assertFalse(self.f.current.posts)
 async def test_uncertain_certificate_issue_does_not_replay(self):
  p=await self.prepared();self.f.mode='add_timeout'
  result=await execute(p,self.f.alt,self.f.store)
  self.assertIn('❌',result)
  count=len(self.f.current.posts)
  await execute(p,self.f.alt,self.f.store)
  self.assertEqual(len(self.f.current.posts),count)
  self.assertEqual(self.f.store.db.execute('SELECT state FROM executions').fetchone()[0],'needs_review')

 async def test_exhausted_membership_hidden_by_loyalty_endpoint_is_verified_by_redemption(self):
  p=await self.prepared();request=self.f.alt._request
  async def hide(method,path,**kw):
   result=await request(method,path,**kw)
   if method=='GET' and path.endswith('/client/20/loyalty') and self.f.current.member['united_balance']==0:
    result['data']['abonements']=[]
   return result
  with patch.object(self.f.alt,'_request',new=hide):
   result=await execute(p,self.f.alt,self.f.store)
  self.assertNotIn('❌',result,result)
  self.assertEqual(self.f.current.created['comment'],'пред 300000')

 async def test_small_old_debt_remains_untouched_and_is_not_in_the_next_comment(self):
  self.f.f.remaining=480
  self.f.f.sale['state']['payment_transactions'][0]['amount']=699520
  p=await self.prepared();result=await execute(p,self.f.alt,self.f.store)
  self.assertNotIn('❌',result,result)
  self.assertEqual(self.f.f.remaining,480)
  self.assertEqual(self.f.current.created['comment'],'пред 300000')
  self.assertEqual(sum(c['balance'] for c in self.f.f.cards),300000)

 async def test_live_counter_in_old_sale_is_advanced_once_and_then_only_checked(self):
  self.f.mode='live_counter'
  self.f.f.sale['state']['loyalty_transactions']=[{'id':401,'document_id':210,'sale_item_id':200,'amount':0,
       'type_id':9,'loyalty_abonement':{'id':80,'is_united_balance':True,'united_balance':1}}]
  p=await self.prepared();result=await execute(p,self.f.alt,self.f.store)
  self.assertNotIn('❌',result,result)
  self.assertEqual(self.f.current.member['united_balance'],0)
  self.assertEqual(self.f.current.created['comment'],'пред 300000')


class OldSessionNewMembershipTests(unittest.IsolatedAsyncioTestCase):
 """Owner 15.12.2026: last old session + money from 1/3 of a new membership opens the new one today."""
 def setUp(self):
  self.f=checkout.VisitCheckoutTests();self.f.setUp()
  self.f.f.sold=True;self.f.f.cards[0]['balance']=0;self.f.f.remaining=0
  self.f.current.member['united_balance']=1
  self.f.f.sale['state']['payment_transactions']=[{'id':400,'document_id':210,'sale_item_id':200,'amount':700000,'account_id':90}]
  self.new=None
  inner=self.f.alt._request
  async def request(method,path,**kw):
   # The shared fake keeps one membership; split the newly sold one into its own record (id 81).
   member=self.f.current.member
   if method=='POST' and path.endswith('/attendance/appointments') and any(l.get('good_id')==300 for l in kw['json']['records'][0]['attendance_good_items']):
    old=copy.deepcopy(member)
    result=await inner(method,path,**kw)
    self.new=copy.deepcopy(member);self.new['id']=81
    member.clear();member.update(old)
    return result
   result=await inner(method,path,**kw)
   if method=='GET' and path.endswith('/client/20/loyalty') and self.new:
    result['data']['abonements']=[m for m in result['data']['abonements'] if m['united_balance']>0]+[copy.deepcopy(self.new)]
   return result
  self.p=patch.object(self.f.alt,'_request',new=request);self.p.start()
 def tearDown(self):
  self.p.stop();self.f.tearDown()
 def plan(self,**updates):
  r=purchase.report(membership_purchase=False,membership_visit=True,pledge=233334,pledge_method='cash',payments=[],total=233334,
                    membership_session=9,debt=466666,prepayment_left=None,membership_type_name='Комплекс 6',membership_price=700000)
  r.update(updates)
  p=build_plan(r,date(2026,12,5),LOCATION)
  p.appointment_id,p.client_id=10,20
  return p
 async def test_old_session_used_then_new_membership_opened_with_debt(self):
  p=self.plan();self.assertFalse(p.questions,p.questions)
  self.assertEqual([s.kind for s in p.steps],['redeem_visit_membership','add_visit_membership','pay_visit_account','mark_attended','create_next'])
  await prepare_plan(p,self.f.alt)
  self.assertFalse(self.f.current.posts)
  self.assertEqual(p.execution_quote['visit_checkout']['mode'],'advance_purchase')
  result=await execute(p,self.f.alt,self.f.store)
  self.assertNotIn('❌',result,result)
  self.assertEqual(self.f.current.member['united_balance'],0)  # old: last session used
  self.assertEqual(self.new['united_balance'],9)  # new: untouched today
  self.assertEqual(self.f.current.remaining,466666)
  rows=self.f.current.sale['state']['payment_transactions']
  self.assertEqual(sum(t['amount'] for t in rows),233334)
  self.assertTrue(all(t['sale_item_id']!=70 for t in rows))  # money only on the new membership
  self.assertEqual(self.f.current.created['comment'],'ост 9/9 долг 466666')
  self.assertEqual(self.f.f.remaining,0)  # the old purchase document is not touched
  count=len(self.f.current.posts);await execute(p,self.f.alt,self.f.store)
  self.assertEqual(len(self.f.current.posts),count)
 async def test_not_last_session_or_wrong_debt_stops_before_any_write(self):
  self.f.current.member['united_balance']=2
  with self.assertRaisesRegex(AltegioError,'последним сеансом'):await prepare_plan(self.plan(),self.f.alt)
  self.f.current.member['united_balance']=1
  with self.assertRaisesRegex(AltegioError,'Долг по отчёту'):await prepare_plan(self.plan(debt=300000),self.f.alt)
  self.assertFalse(self.f.current.posts)
 async def test_below_third_stays_a_prepayment_certificate(self):
  p=self.plan(pledge=233333,total=233333,debt=None)
  self.assertFalse(p.questions,p.questions)
  self.assertNotIn('purchase',p.membership_advance)
