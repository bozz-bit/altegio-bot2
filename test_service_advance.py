import unittest
from datetime import date
from unittest.mock import patch

import test_visit_checkout as fixtures
import test_membership_purchase as purchase
from executor import prepare_plan,execute
from rules import build_plan
from altegio import AltegioError


class ServiceAdvanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=fixtures.VisitCheckoutTests();self.f.setUp()

    def tearDown(self):self.f.tearDown()

    def plan(self,**updates):
        r=purchase.report(membership_purchase=False,membership_visit=False,
            main_services=[{'name':'ЛЭ Комплекс 1','price':100000}],promo=True,
            payments=[{'method':'cash','amount':100000}],pledge=100000,
            pledge_method='cash',total=200000,debt=None)
        r.update(updates)
        p=build_plan(r,date(2026,12,4),self.f.alt.location_id)
        p.appointment_id,p.client_id=10,20
        return p

    async def test_service_and_certificate_paid_once_without_membership_redemption(self):
        p=self.plan();self.assertFalse(p.questions,p.questions)
        await prepare_plan(p,self.f.alt)
        self.assertFalse(self.f.current.posts)
        self.assertNotIn('redeem_visit_membership',[s.kind for s in p.steps])
        result=await execute(p,self.f.alt,self.f.store)
        self.assertNotIn('❌',result,result)
        self.assertFalse(self.f.f.sold)
        self.assertEqual(self.f.current.remaining,0)
        self.assertEqual(self.f.current.created['comment'],'пред 100000')
        self.assertEqual(self.f.f.cards[0]['balance'],100000)
        self.assertEqual(self.f.f.cards[1]['balance'],100000)
        self.assertEqual(sum(t['amount'] for t in self.f.current.sale['state']['payment_transactions']),200000)
        self.assertFalse(self.f.current.sale['state']['loyalty_transactions'])
        count=len(self.f.current.posts);await execute(p,self.f.alt,self.f.store)
        self.assertEqual(len(self.f.current.posts),count)

    async def test_wrong_total_or_price_blocks_before_financial_writes(self):
        p=self.plan(total=190000);self.assertTrue(p.questions)
        p=self.plan(main_services=[{'name':'ЛЭ Комплекс 1','price':110000}],payments=[{'method':'cash','amount':110000}],total=210000)
        with self.assertRaises(AltegioError):await prepare_plan(p,self.f.alt)
        self.assertFalse(self.f.current.posts)

    async def test_no_promo_service_can_be_booked_explicitly_or_inherited(self):
        with self.assertRaises(AltegioError):await self.f.alt._booking_services([40],'Акция Подмышки + Бикини')
        original=self.f.alt._request
        async def request(method,path,**kw):
            r=await original(method,path,**kw)
            if method=='GET' and path.endswith('/services/40') and kw.get('api_version')==2:
                r['data']['attributes']={'title':'Акция Подмышки + Бикини'}
            return r
        with patch.object(self.f.alt,'_request',new=request),self.assertRaises(AltegioError):
            await self.f.alt._booking_services([40],None)
        self.assertFalse(self.f.current.posts)
