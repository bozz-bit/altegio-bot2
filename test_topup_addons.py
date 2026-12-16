import copy
import unittest
from altegio import AltegioError
from executor import execute
from rules import build_plan
from datetime import date
import test_visit_checkout as fixture

class TopupAddonsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=fixture.VisitCheckoutTests();self.f.setUp()
        self.c=self.f.current
        self.c.raw['services'].append({'id':41,'title':'Бритье','cost':50000})
        self.c.sale['state']['items'].append({'id':71,'record_id':10,'service_id':41,'amount':1,'cost_to_pay_total':50000})
        self.c.remaining+=50000
        original=self.f.payload
        def payload():
            value=original()
            value['data'][0]['relationships']['attendance_service_items']['data'].append({'type':'attendance_service_item','id':'71'})
            value['included'].append({'type':'attendance_service_item','id':'71','attributes':{'service_id':41,'quantity':1,'cost_per_unit':50000,'manual_cost':50000,'discount_percent':0},'relationships':{'attendance_service_composite':{'data':None},'assistants':{'data':[]}}})
            return value
        self.f.payload=payload
        request=self.f.request
        async def request_with_booking_services(method,path,**kw):
            result=await request(method,path,**kw)
            if method=='POST' and path.endswith('/appointments') and '/attendance/' not in path:
                self.c.created['services']=[{'id':v['id'],'title':'ЛЭ Комплекс 1','cost':v['cost']} for v in kw['json']['services']]
            return result
        self.f.patch.stop()
        from unittest.mock import patch
        self.f.patch=patch.object(self.f.alt,'_request',new=request_with_booking_services)
        self.f.patch.start()

    def tearDown(self):self.f.tearDown()

    async def test_shaving_paid_once_here_and_excluded_from_membership_topup(self):
        plan=await self.f.prepared(topup=True,main_services=[{'name':'Бритье','price':50000}],
            payments=[{'method':'cash','amount':150000},{'method':'transfer','amount':200000}],total=350000)
        q=plan.execution_quote['topup']
        self.assertEqual((q['addon_amount'],q['topup_amount'],q['core_amount']),(50000,300000,100000))
        result=await execute(plan,self.f.alt,self.f.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.c.remaining,0)
        self.assertEqual(self.f.f.remaining,300000)
        self.assertEqual(self.c.member['united_balance'],2)
        self.assertEqual(sum(r['amount'] for r in self.c.sale['state']['payment_transactions']),350000)
        self.assertEqual(sum(r['amount'] for r in self.c.sale['state']['payment_transactions'] if r['sale_item_id']==71),50000)
        self.assertEqual(sum(r['amount'] for r in self.f.f.sale['state']['loyalty_transactions']),300000)
        count=len(self.c.posts)
        await execute(plan,self.f.alt,self.f.store)
        self.assertEqual(len(self.c.posts),count)

    async def test_excess_ignores_shaving_and_remains_on_certificate_without_pred_comment(self):
        self.f.f.cards[0]['balance']=0
        plan=await self.f.prepared(topup=True,debt_before=506700,debt=0,main_services=[{'name':'Бритье','price':50000}],
            payments=[{'method':'transfer','amount':557000}],total=557000)
        self.assertEqual(plan.execution_quote['topup']['excess'],300)
        result=await execute(plan,self.f.alt,self.f.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(sum(c['balance'] for c in self.f.f.cards),300)
        self.assertEqual(self.c.created['comment'],'ост 2/9')
        self.assertEqual(self.c.created['services'][0]['id'],40)

    async def test_wrong_addon_price_or_missing_line_rejects_before_money(self):
        for price in (40000,60000):
            with self.subTest(price=price),self.assertRaises(AltegioError):
                await self.f.prepared(topup=True,main_services=[{'name':'Бритье','price':price}],
                    payments=[{'method':'transfer','amount':350000}],total=350000)
            self.assertFalse(self.c.posts)

    def test_unknown_extra_service_is_not_treated_as_shaving(self):
        report=fixture.legacy.report()
        report.update(membership_purchase=False,membership_topup=True,main_services=[{'name':'Неизвестная услуга','price':50000}])
        self.assertTrue(build_plan(report,date(2026,12,4)).questions)
