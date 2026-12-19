import copy,sqlite3,unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from datetime import date

from altegio import AltegioError
from rules import Plan,Step,visit_checkout_steps
from executor import prepare_plan,execute
from visit_service_correction import replace_single_service
import test_visit_checkout as checkout


class ReviewedGiftTests(unittest.IsolatedAsyncioTestCase):
 def setUp(self):
  self.f=checkout.VisitCheckoutTests();self.f.setUp();f=self.f
  f.current.raw['services'][0]['cost']=0;f.current.sale['state']['items'][0]['cost_to_pay_total']=0;f.current.remaining=0
  payload=f.payload
  def free_payload():
   result=payload()
   for r in result['included']:
    if r['type']=='attendance_service_item':r['attributes'].update(cost_per_unit=0,manual_cost=0,discount_percent=0)
   return result
  self.mock=patch.object(f,'payload',new=free_payload);self.mock.start()

 def tearDown(self):self.mock.stop();self.f.tearDown()

 def plan(self):
  f=self.f
  p=Plan(client='Тестовая Клиентка',time='09:00',visit_date=date(2020,1,2),location_id=f.alt.location_id,appointment_id=10,client_id=20,
      next_date_missing=True,skip_next_reason='no_next_date',reported_services=[{'name':'ЛЭ Комплекс 1','price':0}],
      approved_gift_service={'location':f.alt.location_id,'appointment':10,'client':20,'visit_date':'2020-01-02','service':40,'approval':'Report explicitly grants this service as a free gift'},
      membership_advance={'amount':200000,'service_payment':0,'deposit':0,'service_payments':[],'payments':[{'method':'transfer','amount':200000}]},
      steps=[Step('mark_attended','Пришла, подарок')])
  visit_checkout_steps(p,'service_advance');return p

 async def test_explicit_free_gift_and_certificate_on_visit_without_membership_redemption(self):
  f=self.f;p=self.plan();await prepare_plan(p,f.alt)
  self.assertFalse(f.current.posts);self.assertEqual(p.execution_quote['due'],0)
  result=await execute(p,f.alt,f.store)
  self.assertNotIn('❌',result,result);self.assertEqual(f.current.remaining,0)
  self.assertEqual(f.current.raw['attendance'],1);self.assertFalse(f.source_member_paid)
  self.assertEqual(sum(t['amount'] for t in f.current.sale['state']['payment_transactions']),200000)
  new=[c for c in f.f.cards if c['id']!=500];self.assertEqual(sum(c['balance'] for c in new),200000)
  self.assertFalse(f.f.sold)
  count=len(f.current.posts);await execute(p,f.alt,f.store);self.assertEqual(len(f.current.posts),count)

 async def test_zero_service_requires_exact_gift_approval_and_cannot_change_client(self):
  for change in ('missing','client','appointment','service'):
   with self.subTest(change=change):
    p=self.plan()
    if change=='missing':p.approved_gift_service=None
    else:p.approved_gift_service[change]+=1
    with self.assertRaises(AltegioError):await prepare_plan(p,self.f.alt)
    self.assertFalse(self.f.current.posts)


class ServiceReplacementTests(unittest.IsolatedAsyncioTestCase):
 async def test_one_unpaid_service_changes_without_touching_comment_and_timeout_is_not_retried(self):
  for timeout in (False,True):
   with self.subTest(timeout=timeout):
    db=sqlite3.connect(':memory:');store=NS(db=db)
    ap=NS(id=10,client_id=20,team_member_id=30,dt='2026-12-10T12:00',services=[{'id':40,'price':605000}])
    record={'comment':'Сохранить','staff_id':30,'date':ap.dt,'client_id':20,'label_ids':[17],
      'attendance_service_items':[dict(id=70,service_id=40,quantity=1,cost_per_unit=605000,manual_cost=605000,discount_percent=0)]}
    sale={'state':{'items':[{'service_id':40,'cost_to_pay_total':605000}],'payment_transactions':[],'loyalty_transactions':[]}}
    alt=NS(location_id=1,get_appointment=AsyncMock(side_effect=lambda key:copy.deepcopy(ap)),validate_actionable=AsyncMock(),
       _raw_record=AsyncMock(return_value={'documents':[{'id':60,'type_id':7,'record_id':10,'company_id':1}]}),_sale=AsyncMock(side_effect=lambda key:copy.deepcopy(sale)))
    posts=[]
    async def request(method,path,**kw):
     if method=='GET':return {'data':{'id':41,'active':1,'is_multi':False}}
     posts.append(path);changed=kw['json']['records'][0];self.assertEqual(changed['comment'],'Сохранить')
     record.update(copy.deepcopy(changed));record['attendance_service_items'][0]['id']=71
     ap.services=[{'id':41,'price':332000}];sale['state']['items']=[{'service_id':41,'cost_to_pay_total':332000}]
     if timeout:raise TimeoutError()
     return {'data':{}}
    alt._request=AsyncMock(side_effect=request)
    args=dict(expected_id=40,expected_price=605000,service_id=41,price=332000,approval='Explicit report: Zone L 332000 and matched client')
    with patch('visit_service_correction.read',new=AsyncMock(side_effect=lambda *a:copy.deepcopy(record))):
     if timeout:
      with self.assertRaises(TimeoutError):await replace_single_service(alt,ap,store,**args)
      with self.assertRaises(AltegioError):await replace_single_service(alt,ap,store,**args)
     else:
      await replace_single_service(alt,ap,store,**args);await replace_single_service(alt,ap,store,**args)
      self.assertEqual(db.execute('select state from visit_price_changes').fetchone()[0],'verified')
    self.assertEqual(len(posts),1);db.close()


if __name__=='__main__':unittest.main()


class GiftDiscountTests(unittest.IsolatedAsyncioTestCase):
 async def test_catalog_price_kept_and_full_discount_verified(self):
  db=sqlite3.connect(':memory:')
  self.addCleanup(db.close)
  ap=NS(id=10,client_id=20,team_member_id=30,dt='2026-12-10T12:00',services=[{'id':40,'price':605000}])
  record={'comment':'Сохранить','attendance_service_items':[
      dict(id=70,service_id=40,quantity=1,cost_per_unit=605000,manual_cost=605000,discount_percent=0)]}
  sale={'state':{'items':[{'service_id':40,'cost_to_pay_total':605000}],'payment_transactions':[],'loyalty_transactions':[]}}
  alt=NS(location_id=1,get_appointment=AsyncMock(side_effect=lambda key:copy.deepcopy(ap)),validate_actionable=AsyncMock(),
      _raw_record=AsyncMock(return_value={'documents':[{'id':60,'type_id':7,'record_id':10,'company_id':1}]}),
      _sale=AsyncMock(side_effect=lambda key:copy.deepcopy(sale)),
      _request=AsyncMock(return_value={'data':dict(id=40,active=1,is_multi=False,price_min=605000,price_max=605000)}))
  async def save(alt, changed, field):
   row=changed[field][0]
   self.assertEqual((row['cost_per_unit'],row['manual_cost'],row['discount_percent']),(605000,605000,100))
   record.update(copy.deepcopy(changed))
   ap.services[0]['price']=sale['state']['items'][0]['cost_to_pay_total']=0
  with patch('visit_service_correction.read',new=AsyncMock(side_effect=lambda *a:copy.deepcopy(record))),patch('visit_service_correction.save_attendance',new=AsyncMock(side_effect=save)) as write:
   for _ in range(2):
    await replace_single_service(alt,ap,NS(db=db),expected_id=40,expected_price=605000,service_id=40,
                                 price=0,allow_free=True,gift_zone=True,approval='Подтверждённая подарочная зона')
   write.assert_awaited_once()
