import copy,sqlite3,unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from altegio import AltegioError
from visit_price import correct_service_price

class PriceCorrectionTests(unittest.IsolatedAsyncioTestCase):
 async def test_unverified_price_blocks_financial_execution(self):
  import test_closing as fixtures
  from executor import execute
  f=fixtures.ClosingTests();f.setUp()
  try:
   plan=await f.prepared()
   f.store.db.execute('CREATE TABLE visit_price_changes(location,appointment,state)')
   f.store.db.execute("INSERT INTO visit_price_changes VALUES(?,?,'started')",(f.alt.location_id,10))
   result=await execute(plan,f.alt,f.store)
   self.assertIn('Оплата и списание запрещены',result)
   self.assertFalse(f.posts)
  finally:f.tearDown()

 async def test_price_only_is_changed_and_unknown_write_is_never_repeated(self):
  for timeout in (False,True):
   with self.subTest(timeout=timeout):
    db=sqlite3.connect(':memory:');store=NS(db=db)
    ap=NS(id=10,client_id=20,team_member_id=30,dt='2026-12-04T12:30',services=[{'id':40,'price':650000}])
    record={'comment':'пред 50к','staff_id':30,'date':ap.dt,'client_id':20,'label_ids':[17],
            'attendance_service_items':[dict(id=70,service_id=40,quantity=1,cost_per_unit=650000,manual_cost=650000,discount_percent=0)]}
    raw={'documents':[{'id':60,'type_id':7,'record_id':10,'company_id':1}]}
    sale={'state':{'payment_transactions':[],'loyalty_transactions':[],'items':[{'cost_to_pay_total':650000}]}}
    alt=NS(location_id=1,get_appointment=AsyncMock(side_effect=lambda key:copy.deepcopy(ap)),
           validate_actionable=AsyncMock(),_raw_record=AsyncMock(return_value=raw),_sale=AsyncMock(side_effect=lambda key:copy.deepcopy(sale)))
    async def post(method,path,**kw):
     self.assertEqual(method,'POST');self.assertEqual(kw['json']['records'][0]['comment'],'пред 50к')
     record.update(copy.deepcopy(kw['json']['records'][0]));ap.services[0]['price']=500000
     sale['state']['items'][0]['cost_to_pay_total']=500000
     if timeout:raise TimeoutError()
    alt._request=AsyncMock(side_effect=post)
    with patch('visit_price.read',new=AsyncMock(side_effect=lambda *a:copy.deepcopy(record))):
     if timeout:
      with self.assertRaises(TimeoutError):await correct_service_price(alt,ap,store,expected_price=650000,price=500000)
      with self.assertRaises(AltegioError):await correct_service_price(alt,ap,store,expected_price=650000,price=500000)
     else:
      await correct_service_price(alt,ap,store,expected_price=650000,price=500000)
      await correct_service_price(alt,ap,store,expected_price=650000,price=500000)
      self.assertEqual(db.execute('SELECT state FROM visit_price_changes').fetchone()[0],'verified')
    self.assertEqual(alt._request.await_count,1)
    db.close()
