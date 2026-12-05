import unittest
from datetime import date
from unittest.mock import patch
from altegio import AltegioError
from executor import execute
from advance_recovery import recover_advance_checkout
import test_membership_advance as fixtures

class AdvanceRecoveryTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.f=fixtures.MembershipAdvanceTests();self.f.setUp()
  self.f.f.mode='live_counter'
  self.f.f.f.sale['state']['loyalty_transactions']=[{'id':401,'document_id':210,'sale_item_id':200,'amount':0,'type_id':9,
       'loyalty_abonement':{'id':80,'is_united_balance':True,'united_balance':1}}]
  self.plan=await self.f.prepared();self.store=self.f.f.store;self.alt=self.f.f.alt
  self.key=self.store.put(1,1,'reviewed report',self.plan,date(2026,12,5))
  self.plan=self.store.claim(self.key,1,1,'ok',date(2026,12,5))
  with patch('visit_checkout.finish',side_effect=AltegioError('Final check interrupted before attendance')):
   result=await execute(self.plan,self.alt,self.store)
  self.assertIn('❌',result)
  self.count=len(self.f.f.current.posts)
 async def asyncTearDown(self):self.f.tearDown()
 async def test_readonly_audit_and_completion_never_replay_money(self):
  manifest=await recover_advance_checkout(self.store,self.alt,self.key,1,1)
  self.assertEqual(manifest['advance'],300000);self.assertEqual(len(self.f.f.current.posts),self.count)
  result=await recover_advance_checkout(self.store,self.alt,self.key,1,1,apply=True)
  self.assertIn('next_appointment_id',result)
  additions=self.f.f.current.posts[self.count:]
  self.assertFalse(any(path.endswith('/payment') or '/attendance/appointments' in path for path,body in additions))
  self.assertEqual(self.f.f.current.raw['attendance'],1)
  self.assertEqual(self.f.f.current.created['comment'],'пред 300000')
  self.assertEqual(sum(c['balance'] for c in self.f.f.f.cards),300000)
  with self.assertRaises(AltegioError):await recover_advance_checkout(self.store,self.alt,self.key,1,1,apply=True)
 async def test_changed_receipt_blocks_recovery_before_any_write(self):
  self.f.f.current.sale['state']['payment_transactions'][0]['amount']-=1
  with self.assertRaises(AltegioError):await recover_advance_checkout(self.store,self.alt,self.key,1,1,apply=True)
  self.assertEqual(len(self.f.f.current.posts),self.count)
